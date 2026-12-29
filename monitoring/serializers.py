"""Serializers for the monitoring API.

Credentials are **write-only** everywhere: ``secret_params`` can be set on a
template but is never serialised back out (a boolean ``has_secrets`` is exposed
instead). Param validation runs the kind's ``validate_params`` so a bad config
is a clean 400, not a runtime ``unknown``.
"""
from __future__ import annotations

import ipaddress
import re
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from api.models import Device, DeviceRole, DeviceType, IPAddress, Platform, Prefix, Site, Status, VRF
from core.json_fields import JSONObjectField
from core.models import Tag
from core.stored_secret import KEY_CHANGED, require_again
from api.serializers import TenantScopedModelSerializer, TenantScopedPrimaryKeyRelatedField

from auth_api.people_scope import (
    ANOTHER,
    MachineData,
    PeopleField,
    PersonId,
    PersonName,
)
from auth_api.people_scope import current as people_now
from oncall.models import OnCallTeam
from .checkers import CheckConfigError, get_checker
from .worker import _split_resolver
from .models import (
    PortUtilizationRule,
    Alert,
    RootCauseIncident,
    AlertRule,
    AcmeOrder,
    Certificate,
    CertificateAssignment,
    CertificateRequest,
    Issuer,
    CertificateBinding,
    SSHHostKey,
    CheckAssignment,
    CheckKind,
    CheckResult,
    CheckState,
    CheckTemplate,
    ConnectProtocol,
    DeviceCredential,
    SharedCredential,
    DeviceSnmp,
    MonitoringEngine,
    MonitoringGap,
    MonitoringDenySubnet,
    MonitoringPolicy,
    MonitoringProfile,
    MonitoringSettings,
    NotificationChannel,
    NotificationSubscription,
    OutpostRelease,
    Silence,
    SnmpProfile,
    SnmpSensor,
    StateTransition,
    WatchedEndpoint,
)


@extend_schema_serializer(component_name="MonitoringIPMini")
class IPMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = IPAddress
        fields = ["id", "ip_address"]


class TemplateMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = CheckTemplate
        fields = ["id", "name", "kind"]


class SecretParamsMergeMixin:
    """``secret_params`` on an edit adds to the stored keys rather than
    replacing them, so a form that sends only the key it changed keeps the
    others (#302); a key sent as ``null`` is removed. Write-only, so a client
    never has the stored keys to send back."""

    def validate_secret_params(self, value):
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise serializers.ValidationError("Expected an object.")
        return value

    def update(self, instance, validated_data):
        if "secret_params" in validated_data:
            merged = {**(instance.secret_params or {}), **validated_data["secret_params"]}
            validated_data["secret_params"] = {k: v for k, v in merged.items() if v is not None}
        return super().update(instance, validated_data)


class SnmpProfileSerializer(SecretParamsMergeMixin, serializers.ModelSerializer):
    """Reusable SNMP credentials. ``secret_params`` is write-only (encrypted at
    rest); reads expose only ``has_secrets``."""

    has_secrets = serializers.SerializerMethodField()
    secret_params = serializers.JSONField(write_only=True, required=False)

    class Meta:
        model = SnmpProfile
        fields = [
            "id", "name", "slug", "version", "params", "secret_params",
            "has_secrets", "timeout_ms", "is_default", "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {"slug": {"required": False}}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not attrs.get("slug") and attrs.get("name"):
            attrs["slug"] = slugify(attrs["name"])[:120] or "snmp"
        return attrs

    #: MAC-table options riding in ``params`` (#284) - the collector's
    #: defaults apply when a key is absent.
    MAC_PARAM_RANGES = {"mac_max_vlans": (1, 1024), "mac_budget_s": (5, 600)}
    MAC_VLAN_CONTEXTS = ("auto", "always", "off")

    def validate_params(self, value):
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise serializers.ValidationError("Expected an object.")
        mode = value.get("mac_vlan_contexts")
        if mode is not None and mode not in self.MAC_VLAN_CONTEXTS:
            raise serializers.ValidationError(
                {"mac_vlan_contexts": "Must be auto, always or off."}
            )
        for key, (low, high) in self.MAC_PARAM_RANGES.items():
            if key not in value or value[key] is None:
                continue
            raw = value[key]
            if isinstance(raw, bool) or not isinstance(raw, (int, str)):
                raise serializers.ValidationError({key: f"{low} to {high}."})
            try:
                n = int(raw)
            except (TypeError, ValueError):
                raise serializers.ValidationError({key: f"{low} to {high}."}) from None
            if not low <= n <= high:
                raise serializers.ValidationError({key: f"{low} to {high}."})
            value = {**value, key: n}
        return value

    def get_has_secrets(self, obj) -> bool:
        return bool(obj.secret_params)


class DeviceSnmpSerializer(serializers.ModelSerializer):
    """Read-only observed SNMP state for a device.

    The raw forwarding table (``fdb``) is not returned: learned MACs are
    served per port by ``/devices/<id>/macs/`` (#284). ``fdb_polled_at`` is
    the last complete MAC-table read and ``fdb_meta`` how the last read went,
    which is what the SNMP card's MAC-table line and *partial* badge need."""

    profile_name = serializers.CharField(source="profile.name", read_only=True, default=None)

    class Meta:
        model = DeviceSnmp
        fields = [
            "id", "device", "vm", "profile", "profile_name", "data",
            "interfaces", "neighbors", "arp", "sensors", "reachable", "error",
            "polled_at", "fdb_polled_at", "fdb_meta",
        ]
        read_only_fields = fields


class CertificateSerializer(serializers.ModelSerializer):
    """An X.509 certificate - public fields only.

    The intrinsic facts are properties of the exact DER bytes the fingerprint
    covers, so they are **read-only**: subject/issuer/serial/fingerprint/validity/
    key can never be edited, whatever a payload says. Only the authored metadata
    (``name``, ``notes``) is writable, and only via PATCH - there is still no way
    for a payload to reach a fact field, which is the outermost layer of "a
    private key is never accepted". ``pem`` is the stored **public** PEM (present
    only for uploaded certs) and is read-only here; it is set by the upload path.

    ``is_expired`` / ``days_until_expiry`` / ``origin`` are derived at read time
    so a stale row can't report itself healthy or mislabel how it came to exist.
    """

    is_expired = serializers.BooleanField(read_only=True)
    days_until_expiry = serializers.FloatField(read_only=True)
    origin = serializers.CharField(read_only=True)
    binding_count = serializers.IntegerField(
        read_only=True, default=0,
        help_text="How many endpoints are on record as having served this "
        "certificate - the size of the blast radius when it expires.",
    )
    assignment_count = serializers.IntegerField(read_only=True, default=0)
    # CA / chain context - the resolved parent in this tenant's inventory, named
    # so the UI can render "issued by <CA>" and walk leaf → root without a lookup.
    issuer_certificate_subject_cn = serializers.CharField(
        source="issuer_certificate.subject_cn", read_only=True, default=None
    )

    class Meta:
        model = Certificate
        fields = [
            "id", "fingerprint_sha256", "subject", "subject_cn", "issuer",
            "issuer_cn", "serial", "san_dns", "san_ip", "not_before",
            "not_after", "is_expired", "days_until_expiry",
            "public_key_algorithm", "public_key_bits", "signature_algorithm",
            "self_signed", "last_seen", "binding_count", "assignment_count",
            # CA modelling.
            "is_ca", "subject_key_id", "authority_key_id", "issuer_certificate",
            "issuer_certificate_subject_cn",
            # Authoring surface.
            "origin", "observed", "uploaded", "pem", "name", "notes",
            "created_at", "updated_at",
        ]
        # Everything intrinsic (and the origin flags/pem) is read-only; only the
        # authored metadata may be written.
        read_only_fields = [
            f for f in fields if f not in ("name", "notes")
        ]


class CertificateUploadSerializer(serializers.Serializer):
    """Input for authoring a certificate from a pasted/uploaded public PEM.

    Only ``pem`` (plus optional metadata) is accepted - the facts are extracted
    from the bytes, never trusted from the payload. The private-key refusal and
    parsing happen in :func:`monitoring.certificates.upload_certificate`.
    """

    pem = serializers.CharField(
        help_text="The public certificate in PEM format (-----BEGIN "
        "CERTIFICATE-----). Never a private key.",
        trim_whitespace=False,
    )
    name = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class CertificateBindingSerializer(serializers.ModelSerializer):
    """An endpoint that served a certificate - read-only, like the certificate.

    This is the row that answers "what breaks when this expires": one
    certificate, N of these. ``chain_depth`` and ``chain_verified`` are
    per-endpoint facts, so they live here rather than on the certificate.
    """

    target_ip_address = serializers.CharField(
        source="target_ip.ip_address", read_only=True, default=None
    )
    endpoint = serializers.CharField(source="endpoint_label", read_only=True)
    certificate_subject_cn = serializers.CharField(
        source="certificate.subject_cn", read_only=True, default=None
    )
    certificate_not_after = serializers.DateTimeField(
        source="certificate.not_after", read_only=True, default=None
    )
    fingerprint_sha256 = serializers.CharField(
        source="certificate.fingerprint_sha256", read_only=True, default=None
    )

    class Meta:
        model = CertificateBinding
        fields = [
            "id", "certificate", "certificate_subject_cn", "certificate_not_after",
            "fingerprint_sha256", "target_ip", "target_ip_address", "port",
            "server_name", "endpoint", "endpoint_key", "chain_depth",
            "chain_verified", "first_seen", "last_seen",
            "created_at", "updated_at",
        ]
        read_only_fields = fields


class SSHHostKeySerializer(serializers.ModelSerializer):
    """A device's SSH host key - public data only, facts read-only.

    Authoring is by pasting an OpenSSH public-key line into ``public_key_line``
    (write-only). The type/blob/fingerprint are parsed from it - never trusted
    from the payload - in :func:`monitoring.ssh_host_keys.upload_host_key`, which
    also refuses private keys. ``device`` is required on upload and read-only
    after it: a host key belongs to one device (#458). The viewset reads it
    from the request and checks it against the active tenant and the user's
    sites."""

    origin = serializers.CharField(read_only=True)
    #: Accepted for where the machine is reached now; a kept login goes only
    #: there. ``accepted_for`` lists every place.
    accepted_here = serializers.SerializerMethodField()
    accepted_for = serializers.SerializerMethodField()

    def get_accepted_here(self, obj) -> bool:
        from .host_key_trust import Reach

        reach = self.context.setdefault("reach", {})
        if obj.tenant_id not in reach:
            reach[obj.tenant_id] = Reach(obj.tenant)
        return reach[obj.tenant_id].counts_here(obj)

    def get_accepted_for(self, obj) -> list[str]:
        return sorted({
            str(a.address) if a.port == 22 else f"{a.address} port {a.port}"
            for a in obj.acceptances.all() if not a.checks_only})

    device_name = serializers.CharField(
        source="device.name", read_only=True, default=None
    )
    virtual_machine_name = serializers.CharField(
        source="virtual_machine.name", read_only=True, default=None
    )
    public_key_line = serializers.CharField(
        write_only=True, required=False, trim_whitespace=False,
        help_text="An OpenSSH public-key line: 'ssh-ed25519 AAAA… comment'.",
    )

    class Meta:
        model = SSHHostKey
        fields = [
            "id", "device", "device_name", "virtual_machine",
            "virtual_machine_name", "ip_address", "key_type", "public_key",
            "fingerprint_sha256", "comment", "bits", "origin", "observed",
            "uploaded", "accepted_here", "accepted_for", "first_seen", "last_seen",
            "created_at", "updated_at", "public_key_line",
        ]
        # Every fact is derived from the pasted key or the collector; the client
        # only supplies device (or virtual_machine) + public_key_line.
        read_only_fields = [
            "id", "device", "virtual_machine", "ip_address", "key_type", "public_key",
            "fingerprint_sha256",
            "comment", "bits", "origin", "observed", "uploaded", "first_seen",
            "last_seen", "created_at", "updated_at",
        ]


class DeviceCredentialSerializer(TenantScopedModelSerializer):
    """A device login. The secret value is **never** serialised back - only
    whether one is set. Fetching it is the viewset's ``reveal`` action.

    Two sourcing modes (``secret_managed``):

    * **Managed** (default): the operator types the secret once via the
      write-only ``password`` / ``private_key`` / ``passphrase`` fields, and the
      viewset stores it in the active secret store under a Danbyte-owned ref.
      ``secret_path`` is derived server-side and ignored on input (#315).
    * **External**: ``secret_managed=false`` + ``secret_path`` points at a path
      the operator manages themselves (e.g. an existing Vault path). The path
      is checked for traversal and against every tenant's managed namespace
      here; who may set one is the viewset's call (a deployment admin).
    """

    device_name = serializers.CharField(
        source="device.name", read_only=True, default=None
    )
    virtual_machine_name = serializers.CharField(
        source="virtual_machine.name", read_only=True, default=None
    )
    # Write-only secret material - accepted on create/update, never returned.
    password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    private_key = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    passphrase = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    #: A WinRM certificate credential's client certificate (PEM).
    certificate = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    secret_set = serializers.SerializerMethodField()

    def get_secret_set(self, obj) -> bool:
        # A managed credential has its secret once a ref is assigned; an external
        # one always "has" one by reference. Cheap, never touches the store.
        return bool(obj.secret_path)

    class Meta:
        model = DeviceCredential
        fields = [
            "id", "device", "device_name", "virtual_machine",
            "virtual_machine_name", "name", "kind", "username", "port",
            "scheme", "secret_managed", "secret_provider", "secret_path",
            "secret_set", "password", "private_key", "passphrase", "certificate",
            "description", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "secret_set", "created_at", "updated_at"]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # Exactly one host: a device or (#451) a VM.
        device = attrs.get("device", getattr(self.instance, "device", None))
        vm = attrs.get("virtual_machine", getattr(self.instance, "virtual_machine", None))
        if (device is None) == (vm is None):
            raise serializers.ValidationError(
                {"device": "Give a device or a virtual machine, not both."}
            )
        require_ssh_user_name(self, attrs)
        managed = attrs.get(
            "secret_managed",
            getattr(self.instance, "secret_managed", True),
        )
        if managed:
            # The ref is derived from the row when the secret is written; a
            # client-supplied path is ignored, on create and on update. A
            # credential turned from external to managed drops its old path
            # until a secret is typed.
            attrs.pop("secret_path", None)
            # The store is stamped when the secret is written (#511).
            attrs.pop("secret_provider", None)
            if self.instance is not None and not self.instance.secret_managed:
                attrs["secret_path"] = ""
            return attrs
        path = attrs.get("secret_path", getattr(self.instance, "secret_path", ""))
        if not path:
            raise serializers.ValidationError(
                {"secret_path": "Required for an external-reference credential."}
            )
        # A new or changed external path is checked here: hygiene always, the
        # active store's own layout rule when there is one. An unchanged path
        # is left to read time, which checks every path on every store, so a
        # row saved before these rules can still have its login details edited
        # and is refused where it matters - at reveal and connect.
        unchanged = (
            self.instance is not None
            and not self.instance.secret_managed
            and path == self.instance.secret_path
        )
        if unchanged:
            return attrs
        from .secret_store import (
            SecretPathError,
            active_secret_store,
            validate_external_path,
        )

        try:
            validate_external_path(active_secret_store(), path)
        except SecretPathError as exc:
            raise serializers.ValidationError({"secret_path": str(exc)}) from exc
        return attrs


def require_ssh_user_name(serializer, attrs) -> None:
    """An SSH credential names its user: nothing guesses ``root``. Checked on
    create and whenever the kind or the user name is written, so an older
    row without one still loads and can have other fields changed."""
    inst = serializer.instance
    if inst is not None and "kind" not in attrs and "username" not in attrs:
        return
    kind = attrs.get("kind", getattr(inst, "kind", ""))
    username = attrs.get("username", getattr(inst, "username", "")) or ""
    if kind in (DeviceCredential.Kind.SSH_PASSWORD, DeviceCredential.Kind.SSH_KEY):
        if not username.strip():
            raise serializers.ValidationError({"username": "Required for an SSH login."})


def shared_credential_site_limit(user, tenant, action: str):
    """The sites a person's ``sharedcredential`` grant for ``action`` is
    limited to: ``None`` = any (superuser, or one grant without sites),
    else the union of the granting permissions' sites. A shared credential
    is not one site's row (its sites are a match scope), so this is checked
    by the serializer and viewset rather than through a site path."""
    if user is None or user.is_superuser:
        return None
    from auth_api import rbac

    perms = rbac._granting_perms(user, tenant, "sharedcredential", action)
    if not perms:
        return None  # not granted at all: the RBAC gate refuses it first
    ids: set = set()
    for perm in perms:
        sids = {s.pk for s in perm.sites.all()}
        if not sids:
            return None
        ids |= sids
    return ids


class SharedCredentialSerializer(TenantScopedModelSerializer):
    """A shared login. Write-only secret fields as on a device credential
    (``password``, ``private_key``, ``passphrase``); reads carry
    ``secret_set`` only. Scope ids resolve inside the active tenant."""

    password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False)
    private_key = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False)
    passphrase = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False)
    certificate = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False)
    secret_set = serializers.SerializerMethodField()
    role_ids = TenantScopedPrimaryKeyRelatedField(
        source="roles", many=True, required=False, queryset=DeviceRole.objects.all())
    device_type_ids = TenantScopedPrimaryKeyRelatedField(
        source="device_types", many=True, required=False, queryset=DeviceType.objects.all())
    platform_ids = TenantScopedPrimaryKeyRelatedField(
        source="platforms", many=True, required=False, queryset=Platform.objects.all())
    site_ids = TenantScopedPrimaryKeyRelatedField(
        source="sites", many=True, required=False, queryset=Site.objects.all())
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", many=True, required=False, queryset=Tag.objects.all())
    scope = serializers.SerializerMethodField()
    device_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False, max_length=1000,
        help_text="The devices it is set on by hand, besides its scope. Each one added or "
                  "removed takes *change* on that device; those you can't see stay.")
    virtual_machine_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False, max_length=1000,
        help_text="The same for virtual machines.")
    named_hosts = serializers.SerializerMethodField(
        help_text="How many hosts it was set on by hand, besides its scope.")
    hosts = serializers.SerializerMethodField(
        help_text="`count`: the hosts it is used on that you may see. `hidden`: how many more.")
    last_used_at = serializers.SerializerMethodField()
    times_used = serializers.SerializerMethodField()
    why = serializers.SerializerMethodField(
        help_text="Asked for one host (`?device=`, `?virtual_machine=`): what brings it there.")

    class Meta:
        model = SharedCredential
        fields = [
            "id", "name", "kind", "username", "port", "secret_managed",
            "secret_provider", "secret_path", "secret_set", "password", "private_key",
            "passphrase", "certificate", "description", "enabled", "weight", "fall_through",
            "applies_to_devices", "applies_to_vms", "all_hosts", "role_ids",
            "device_type_ids", "platform_ids", "site_ids", "tag_ids", "scope",
            "named_hosts", "hosts", "last_used_at", "times_used", "why", "device_ids", "virtual_machine_ids",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "secret_set", "scope", "named_hosts", "hosts", "last_used_at",
                            "times_used", "why", "created_at", "updated_at"]

    def get_secret_set(self, obj) -> bool:
        return bool(obj.secret_path)

    def _of(self, obj) -> dict:
        """What the view read for all rows of the page at once."""
        return getattr(self.context.get("view"), "of_rows", {}).get(obj.pk, {})

    def get_hosts(self, obj) -> dict | None:
        return self._of(obj).get("hosts")

    def get_last_used_at(self, obj):
        return self._of(obj).get("last_used_at")

    def get_times_used(self, obj) -> int | None:
        return self._of(obj).get("times_used")

    def get_why(self, obj) -> list | None:
        return getattr(self.context.get("view"), "why_here", {}).get(obj.pk)

    def get_named_hosts(self, obj) -> int:
        return len(obj.devices.all()) + len(obj.virtual_machines.all())

    def get_scope(self, obj) -> dict:
        return {
            "roles": [{"id": str(r.pk), "name": r.name, "color": getattr(r, "color", "")}
                      for r in obj.roles.all()],
            "device_types": [{"id": str(d.pk), "name": d.name or d.model}
                             for d in obj.device_types.all()],
            "platforms": [{"id": str(p.pk), "name": p.name} for p in obj.platforms.all()],
            "sites": [{"id": str(x.pk), "name": x.name} for x in obj.sites.all()],
            "tags": [{"id": str(t.pk), "name": t.name, "color": getattr(t, "color", "")}
                     for t in obj.tags.all()],
        }

    def save(self, **kwargs):
        # With its tags or checks, or not at all: a refused tag leaves no row behind
        # that applies to more hosts than asked for.
        with transaction.atomic():
            return super().save(**kwargs)

    def validate_name(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Required.")
        return value

    def validate_weight(self, value):
        if not 0 <= value <= 10000:
            raise serializers.ValidationError("From 0 to 10000.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        inst = self.instance

        def cur(name, m2m=False):
            if name in attrs:
                return attrs[name]
            if inst is None:
                return [] if m2m else None
            return list(getattr(inst, name).all()) if m2m else getattr(inst, name)

        require_ssh_user_name(self, attrs)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        from api.views import _get_active_tenant

        tenant = _get_active_tenant(request) if request is not None else None
        limit = shared_credential_site_limit(
            user, tenant, "change" if inst is not None else "add")
        if limit is not None:
            sites = {s.pk for s in cur("sites", m2m=True)}
            if cur("all_hosts") or not sites or not sites <= limit:
                raise serializers.ValidationError(
                    {"site_ids": "Name only sites you manage; a site role cannot share a "
                                 "credential tenant-wide."})
        # Managed / external secret: the DeviceCredential rules.
        managed = attrs.get("secret_managed", getattr(inst, "secret_managed", True))
        if managed:
            attrs.pop("secret_path", None)
            attrs.pop("secret_provider", None)
            if inst is not None and not inst.secret_managed:
                attrs["secret_path"] = ""
            return attrs
        path = attrs.get("secret_path", getattr(inst, "secret_path", ""))
        if not path:
            raise serializers.ValidationError(
                {"secret_path": "Required for an external-reference credential."})
        if inst is not None and not inst.secret_managed and path == inst.secret_path:
            return attrs
        from .secret_store import SecretPathError, active_secret_store, validate_external_path

        try:
            validate_external_path(active_secret_store(), path)
        except SecretPathError as exc:
            raise serializers.ValidationError({"secret_path": str(exc)}) from exc
        return attrs


class ConnectProtocolSerializer(serializers.ModelSerializer):
    """A user-defined device access method (a launch-URL template).

    Plain tenant-scoped CRUD - no secret is involved. The template is rendered
    into a URL client-side at launch; the server only stores the template.

    Optional targeting: ``device_type_ids`` / ``role_ids`` restrict which devices
    offer the protocol (empty = all). A device matches when its device_type is in
    ``device_types`` OR its role is in ``roles`` - the ``?device=<id>`` list
    filter applies exactly that union."""

    device_type_ids = TenantScopedPrimaryKeyRelatedField(
        source="device_types", many=True, required=False,
        queryset=DeviceType.objects.all(),
    )
    role_ids = TenantScopedPrimaryKeyRelatedField(
        source="roles", many=True, required=False,
        queryset=DeviceRole.objects.all(),
    )
    device_types_detail = serializers.SerializerMethodField()
    roles_detail = serializers.SerializerMethodField()

    def get_device_types_detail(self, obj) -> list:
        return [{"id": str(d.pk), "name": d.model} for d in obj.device_types.all()]

    def get_roles_detail(self, obj) -> list:
        return [{"id": str(r.pk), "name": r.name} for r in obj.roles.all()]

    class Meta:
        model = ConnectProtocol
        fields = [
            "id", "name", "url_template", "icon", "default_port", "weight",
            "enabled", "description", "device_type_ids", "role_ids",
            "device_types_detail", "roles_detail", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "device_types_detail", "roles_detail", "created_at", "updated_at",
        ]


class CertificateAssignmentSerializer(TenantScopedModelSerializer):
    """Declares that a certificate should be presented by some object.

    The generic ``(object_type, object_id)`` target is validated for existence
    *in the active tenant* by the viewset (it lives in the ``api`` app and is
    resolved by label). Here we only guard the shape of ``object_type`` and
    expose read-only certificate context for the assignment lists.
    """

    certificate_subject_cn = serializers.CharField(
        source="certificate.subject_cn", read_only=True, default=None
    )
    certificate_fingerprint = serializers.CharField(
        source="certificate.fingerprint_sha256", read_only=True, default=None
    )
    certificate_not_after = serializers.DateTimeField(
        source="certificate.not_after", read_only=True, default=None
    )
    # The generic target as a human sees it: "10.0.0.1", "sw1" - not the raw
    # UUID. `object_context` carries the disambiguator that matters for the type
    # (an IP's VRF, a device's site), so an assignment reads without a lookup.
    object_label = serializers.SerializerMethodField()
    object_type_label = serializers.SerializerMethodField()
    object_context = serializers.SerializerMethodField()

    def _target(self, obj):
        """Resolve the assignment's (object_type, object_id) to the instance,
        cached on the serializer-bound assignment to avoid a double query."""
        if not hasattr(obj, "_resolved_target"):
            from auth_api.object_types import model_for

            model = model_for((obj.object_type or "").split(".")[-1])
            obj._resolved_target = (
                model.objects.filter(pk=obj.object_id).first() if model else None
            )
        return obj._resolved_target

    def get_object_label(self, obj) -> str:
        target = self._target(obj)
        return str(target) if target is not None else str(obj.object_id)

    def get_object_type_label(self, obj) -> str:
        from auth_api.object_types import model_for

        model = model_for((obj.object_type or "").split(".")[-1])
        return str(model._meta.verbose_name).title() if model else obj.object_type

    def get_object_context(self, obj) -> str:
        """A short disambiguator for the target: an IP's VRF (or "Global"),
        a device/VM's site. Empty when the type has no useful context."""
        target = self._target(obj)
        if target is None:
            return ""
        # IPAddress → VRF (nullable = the global table).
        if hasattr(target, "vrf_id"):
            return target.vrf.name if target.vrf_id else "Global"
        # Device / VirtualMachine → site.
        if getattr(target, "site_id", None):
            return target.site.name
        return ""

    def validate_object_type(self, value):
        from auth_api.object_types import is_registered

        value = (value or "").strip().lower()
        # Resolve by the model's registry slug (e.g. "device"), the same shape
        # ContactAssignment targets use, accepting the "app.model" label form.
        slug = value.split(".")[-1]
        if not is_registered(slug):
            raise serializers.ValidationError(
                "Unknown object type. Use e.g. api.device, api.ipaddress, "
                "api.virtualmachine, api.service."
            )
        return value

    class Meta:
        model = CertificateAssignment
        fields = [
            "id", "certificate", "certificate_subject_cn",
            "certificate_fingerprint", "certificate_not_after",
            "object_type", "object_id", "object_label", "object_type_label",
            "object_context", "notes", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class CertificateRequestSerializer(serializers.ModelSerializer):
    """A CSR request - read view. The private key is never here (it lives in the
    secret store); the public CSR is. Only ``notes`` is writable via PATCH."""

    key_spec_display = serializers.CharField(source="get_key_spec_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    created_by_name = PersonName(source="created_by")
    issued_certificate_subject_cn = serializers.CharField(
        source="issued_certificate.subject_cn", read_only=True, default=None
    )

    class Meta:
        model = CertificateRequest
        fields = [
            "id", "common_name", "organization", "organizational_unit",
            "country", "state", "locality", "san_dns", "san_ip",
            "key_spec", "key_spec_display", "status", "status_display",
            "csr_pem", "issued_certificate", "issued_certificate_subject_cn",
            "created_by_name", "notes", "created_at", "updated_at",
        ]
        read_only_fields = [f for f in fields if f != "notes"]


class IssuerSerializer(serializers.ModelSerializer):
    """An external CA connector. The EAB HMAC is write-only (stored encrypted);
    the ACME account key never appears here (it lives in the secret store)."""

    eab_hmac = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    eab_hmac_set = serializers.SerializerMethodField()
    # The TSIG secret for RFC2136 DNS-01 auto-publish - write-only, encrypted at
    # rest in ``secrets`` exactly like the EAB HMAC.
    tsig_secret = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    tsig_secret_set = serializers.SerializerMethodField()
    account_registered = serializers.SerializerMethodField()
    # The private CA's certificate(s), PEM. Public, so read and written in the
    # clear; normalized to the certificates alone on save.
    ca_certificate = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False,
        max_length=64 * 1024 + 1024,
    )
    ca_certificate_info = serializers.SerializerMethodField()

    class Meta:
        model = Issuer
        fields = [
            "id", "name", "kind", "enabled", "directory_url", "contact_email",
            "eab_kid", "eab_hmac", "eab_hmac_set", "verify_tls", "ca_certificate",
            "ca_certificate_info",
            "dns_provider", "dns_settings", "tsig_secret", "tsig_secret_set",
            "account_registered", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_ca_certificate(self, value: str) -> str:
        from .acme_trust import CaCertificateError, normalize

        try:
            return normalize(value)
        except CaCertificateError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def get_ca_certificate_info(self, obj) -> list[dict]:
        """Subject, expiry and fingerprint of each stored CA certificate."""
        from .acme_trust import describe

        return describe(obj.ca_certificate) if obj.ca_certificate else []

    # Write-only secrets → the encrypted ``secrets`` map, keyed by field name.
    _SECRET_FIELDS = {"eab_hmac": "eab_hmac", "tsig_secret": "tsig_secret"}

    def get_eab_hmac_set(self, obj) -> bool:
        return bool((obj.secrets or {}).get("eab_hmac"))

    def get_tsig_secret_set(self, obj) -> bool:
        return bool((obj.secrets or {}).get("tsig_secret"))

    def get_account_registered(self, obj) -> bool:
        return bool(obj.account_uri)

    def _apply_secrets(self, secrets: dict, validated_data) -> dict:
        for field, key in self._SECRET_FIELDS.items():
            value = validated_data.pop(field, None)
            if value is None:
                continue  # not supplied - leave the stored secret untouched
            if value:
                secrets[key] = value
            else:
                secrets.pop(key, None)
        return secrets

    def create(self, validated_data):
        secrets = self._apply_secrets({}, validated_data)
        instance = Issuer(**validated_data)
        if secrets:
            instance.secrets = secrets
        instance.save()
        return instance

    def update(self, instance, validated_data):
        instance.secrets = self._apply_secrets(dict(instance.secrets or {}), validated_data)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        return instance


class AcmeOrderSerializer(serializers.ModelSerializer):
    """An ACME issuance order - read view (created/driven by the engine)."""

    issuer_name = serializers.CharField(source="issuer.name", read_only=True)
    request_common_name = serializers.CharField(
        source="request.common_name", read_only=True, default=None
    )
    issued_certificate_subject_cn = serializers.CharField(
        source="issued_certificate.subject_cn", read_only=True, default=None
    )
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = AcmeOrder
        fields = [
            "id", "issuer", "issuer_name", "request", "request_common_name",
            "status", "status_display", "challenge_type", "identifiers",
            "challenges", "error", "issued_certificate",
            "issued_certificate_subject_cn", "created_at", "updated_at",
        ]
        read_only_fields = fields


class SnmpSensorSerializer(TenantScopedModelSerializer):
    """A user-defined SNMP health sensor (OID → inventory-item status)."""

    device_type_name = serializers.CharField(
        source="device_type.name", read_only=True, default=None
    )

    class Meta:
        model = SnmpSensor
        fields = [
            "id", "name", "slug", "description", "device_type",
            "device_type_name", "oid", "walk", "item_kind", "name_template",
            "value_map", "absent_status", "apply_mode", "enabled",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {"slug": {"required": False}}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not attrs.get("slug") and attrs.get("name"):
            attrs["slug"] = slugify(attrs["name"])[:120] or "sensor"
        vm = attrs.get("value_map")
        if vm is not None and not isinstance(vm, dict):
            raise serializers.ValidationError(
                {"value_map": "Must be an object mapping raw value → status slug."}
            )
        return attrs


class CheckTemplateSerializer(SecretParamsMergeMixin, serializers.ModelSerializer):
    has_secrets = serializers.SerializerMethodField()
    usage_count = serializers.SerializerMethodField()
    secret_params = serializers.JSONField(write_only=True, required=False)
    # Not the model's CheckKind choices: those are only the built-ins, and a
    # registered kind (zabbix, a plugin) would be refused before validate_kind
    # checks the registry.
    kind = serializers.CharField(max_length=32)

    class Meta:
        model = CheckTemplate
        fields = [
            "id", "name", "slug", "kind", "params", "secret_params",
            "has_secrets", "usage_count", "interval_seconds", "interval_ms",
            "record_every_seconds", "timeout_ms",
            "retries", "rise", "fall", "degraded_enabled", "enabled",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {"slug": {"required": False}}

    def get_has_secrets(self, obj) -> bool:
        return bool(obj.secret_params)

    def get_usage_count(self, obj) -> int:
        # Prefer an annotation (list view) to avoid N+1; fall back to a count.
        n = getattr(obj, "assignment_count", None)
        return n if n is not None else obj.assignments.count()

    def validate_kind(self, value):
        # The checker registry is the source of truth (built-ins + plugin kinds),
        # not the CheckKind enum - so a plugin-registered kind validates too.
        if get_checker(value) is None:
            raise serializers.ValidationError(f"unknown kind '{value}'")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        params = attrs.get("params", getattr(self.instance, "params", {}) or {})
        checker = get_checker(kind)
        if checker is not None:
            try:
                checker.validate_params(params)
            except CheckConfigError as e:
                raise serializers.ValidationError({"params": str(e)})
        if not attrs.get("slug") and attrs.get("name"):
            attrs["slug"] = slugify(attrs["name"])[:120] or "check"
        # The fast lane's floors: a datagram every 200 ms is fine, a TCP
        # handshake every 200 ms to one host is not. A timeout longer than
        # the interval would queue probes on each other, so the interval is
        # also the timeout's ceiling.
        interval_ms = attrs.get("interval_ms", getattr(self.instance, "interval_ms", None))
        if interval_ms:
            from .fastlane import MAX_INTERVAL_MS, min_interval_ms

            floor = min_interval_ms(kind)
            if interval_ms < floor or interval_ms > MAX_INTERVAL_MS:
                raise serializers.ValidationError({
                    "interval_ms": f"{floor}-{MAX_INTERVAL_MS} ms for a {kind} check.",
                })
            timeout = attrs.get("timeout_ms", getattr(self.instance, "timeout_ms", 2000))
            if timeout > interval_ms:
                attrs["timeout_ms"] = interval_ms
        record = attrs.get("record_every_seconds")
        if record is not None and record < 5:
            raise serializers.ValidationError({"record_every_seconds": "At least 5 seconds."})
        return attrs


class CheckAssignmentSerializer(TenantScopedModelSerializer):
    template_detail = TemplateMiniSerializer(source="template", read_only=True)
    target_kind = serializers.CharField(read_only=True)
    exclusions = TenantScopedPrimaryKeyRelatedField(
        many=True, queryset=IPAddress.objects.all(), required=False
    )

    class Meta:
        model = CheckAssignment
        fields = [
            "id", "template", "template_detail", "ip_address", "prefix",
            "target_kind", "schedule_mode", "overrides", "enabled",
            "apply_to_children", "exclusions", "created_at",
        ]
        read_only_fields = ["created_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is None:
            self.fields["exclusions"].queryset = IPAddress.objects.none()
            return

        from api.views import _get_active_tenant
        from auth_api import rbac

        tenant = _get_active_tenant(request)
        qs = IPAddress.objects.none()
        if tenant is not None:
            qs = rbac.restrict_queryset(
                IPAddress.objects.filter(tenant=tenant),
                request.user,
                tenant,
                "ipaddress",
                "view",
            )
        self.fields["exclusions"].queryset = qs

    def validate(self, attrs):
        attrs = super().validate(attrs)
        ip = attrs.get("ip_address", getattr(self.instance, "ip_address", None))
        prefix = attrs.get("prefix", getattr(self.instance, "prefix", None))
        if bool(ip) == bool(prefix):
            raise serializers.ValidationError(
                "Assign to exactly one target - an IP or a prefix, not both."
            )
        return attrs


class MonitoringProfileSerializer(TenantScopedModelSerializer):
    template_detail = TemplateMiniSerializer(source="templates", many=True, read_only=True)

    class Meta:
        model = MonitoringProfile
        fields = [
            "id", "name", "slug", "description", "enabled", "templates",
            "template_detail", "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {"slug": {"required": False}}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not attrs.get("slug") and attrs.get("name"):
            attrs["slug"] = slugify(attrs["name"])[:120] or "profile"
        return attrs


class MonitoringPolicySerializer(TenantScopedModelSerializer):
    json_texts = ("match_tags",)

    profile_detail = MonitoringProfileSerializer(source="profiles", many=True, read_only=True)
    template_detail = TemplateMiniSerializer(source="templates", many=True, read_only=True)

    class Meta:
        model = MonitoringPolicy
        fields = [
            "id", "scope", "vrf", "device_type", "device_role", "device",
            "prefix", "target_site", "region", "platform",
            "match_tags", "match_name", "match_interface", "match_hardware",
            "enabled", "inherit", "target", "interval_seconds",
            "profiles", "profile_detail", "templates", "template_detail",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def save(self, **kwargs):
        # With its tags or checks, or not at all: a refused tag leaves no row behind
        # that applies to more hosts than asked for.
        with transaction.atomic():
            return super().save(**kwargs)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from .policy_scopes import TARGET_FIELDS, target_field

        scope = attrs.get("scope", getattr(self.instance, "scope", ""))
        targets = {
            field: attrs.get(field, getattr(self.instance, field, None))
            for field in TARGET_FIELDS
        }
        expected = target_field(scope)
        for key, value in targets.items():
            if key == expected:
                if value is None:
                    raise serializers.ValidationError({key: "Required for this scope."})
            elif value is not None:
                raise serializers.ValidationError({key: "Must be empty for this scope."})
        return attrs


class MonitoringDenySubnetSerializer(TenantScopedModelSerializer):
    vrf_detail = serializers.SerializerMethodField()

    class Meta:
        model = MonitoringDenySubnet
        fields = ["id", "vrf", "vrf_detail", "cidr", "description", "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]

    def get_vrf_detail(self, obj):
        if obj.vrf_id is None:
            return None
        return {"id": str(obj.vrf_id), "name": obj.vrf.name, "rd": obj.vrf.rd}

    def validate_cidr(self, value):
        import ipaddress

        try:
            return str(ipaddress.ip_network(value, strict=False))
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))


class CheckStateSerializer(serializers.ModelSerializer):
    target_ip = IPMiniSerializer(read_only=True)
    template = TemplateMiniSerializer(read_only=True)

    class Meta:
        model = CheckState
        fields = [
            "id", "target_ip", "template", "kind", "status", "since",
            "last_checked", "last_latency_ms", "consecutive_success",
            "consecutive_fail", "next_run",
        ]


class _EngineSourceMixin(serializers.Serializer):
    """Who answered, on a history row: ``engine`` {id, name} or null, and the
    one-word ``source`` the lists facet on. Null engine reads as local - true
    for the core's workers and, honestly, for every row written before the
    column existed."""

    engine = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()

    def get_engine(self, obj) -> dict | None:
        if not obj.engine_id:
            return None
        return {"id": str(obj.engine_id), "name": obj.engine.name}

    def get_source(self, obj) -> str:
        from .engines import source_of

        return source_of(obj.engine if obj.engine_id else None)


class CheckResultSerializer(_EngineSourceMixin, TenantScopedModelSerializer):
    template_name = serializers.CharField(source="template.name", read_only=True, default=None)

    class Meta:
        model = CheckResult
        fields = [
            "id", "template", "template_name", "kind", "status",
            "latency_ms", "detail", "timestamp", "engine", "source",
        ]


class StateTransitionSerializer(_EngineSourceMixin, TenantScopedModelSerializer):
    template_name = serializers.CharField(source="template.name", read_only=True, default=None)
    target_ip = serializers.SerializerMethodField()

    class Meta:
        model = StateTransition
        fields = [
            "id", "target_ip", "template", "template_name", "kind",
            "from_status", "to_status", "at", "detail", "engine", "source",
        ]

    def get_target_ip(self, obj):
        if not obj.target_ip_id:
            return None
        return {"id": str(obj.target_ip_id), "ip_address": obj.target_ip.ip_address}


class MonitoringSettingsSerializer(TenantScopedModelSerializer):
    skip_ip_statuses = TenantScopedPrimaryKeyRelatedField(
        many=True, queryset=Status.objects.all(), required=False
    )
    skip_ip_status_detail = serializers.SerializerMethodField()
    flap_exclude_ip_statuses = TenantScopedPrimaryKeyRelatedField(
        many=True, queryset=Status.objects.all(), required=False
    )
    flap_exclude_ip_status_detail = serializers.SerializerMethodField()
    outpost_repo_token = JSONObjectField(write_only=True, required=False, texts=True)
    outpost_repo_token_set = serializers.SerializerMethodField()
    arp_source_devices = TenantScopedPrimaryKeyRelatedField(
        queryset=Device.objects.all(), required=False, many=True
    )
    snmp_default_vrf = serializers.SerializerMethodField()
    snmp_default_vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="snmp_default_vrf", write_only=True, required=False,
        allow_null=True, queryset=VRF.objects.all(),
    )

    def get_snmp_default_vrf(self, obj):
        return (
            {"id": str(obj.snmp_default_vrf_id), "name": obj.snmp_default_vrf.name}
            if obj.snmp_default_vrf_id
            else None
        )
    arp_source_devices_detail = serializers.SerializerMethodField()

    def validate_dns_resolvers(self, value):
        """IP literals only, at most three.

        Deliberately **not** SSRF-guarded: an internal resolver on RFC1918
        space is the entire point of the setting, and the same exemption
        already applies to admin-configured DNS in acme_engine.
        """
        if not isinstance(value, list):
            raise serializers.ValidationError("Expected a list of addresses.")
        cleaned = []
        for raw in value:
            entry = str(raw or "").strip()
            if not entry:
                continue
            host, port = _split_resolver(entry)
            try:
                ipaddress.ip_address(host)
            except ValueError:
                raise serializers.ValidationError(
                    f"«{entry}» is not an IP address. Resolvers are queried "
                    f"directly, so a hostname would need resolving first."
                ) from None
            if not 1 <= port <= 65535:
                raise serializers.ValidationError(f"«{entry}» has a bad port.")
            cleaned.append(entry)
        if len(cleaned) > 3:
            raise serializers.ValidationError(
                "Three resolvers is the most that is useful - each one is only "
                "tried when the one before it fails to respond at all."
            )
        return cleaned

    def validate_spike_factor(self, value):
        if not 1.0 < value <= 100.0:
            raise serializers.ValidationError("Must be above 1 and at most 100.")
        return value

    def validate_spike_floor_ms(self, value):
        """{kind: ms}: known check kinds, non-negative numbers."""
        from .models import CheckKind

        if not isinstance(value, dict):
            raise serializers.ValidationError("Expected {kind: milliseconds}.")
        kinds = set(CheckKind.values)
        cleaned = {}
        for kind, ms in value.items():
            if kind not in kinds:
                raise serializers.ValidationError(f"«{kind}» is not a check kind.")
            try:
                ms = float(ms)
            except (TypeError, ValueError):
                raise serializers.ValidationError(f"«{kind}»: expected a number.") from None
            if not 0 <= ms <= 60_000:
                raise serializers.ValidationError(f"«{kind}»: 0 to 60000 ms.")
            cleaned[kind] = ms
        return cleaned

    class Meta:
        model = MonitoringSettings
        fields = [
            "global_enabled", "default_interval_seconds", "stale_after_scans",
            "stale_after_days", "skip_ip_statuses", "skip_ip_status_detail",
            "snmp_import_not_present",
            "snmp_update_only", "snmp_skip_unrouted_vlans",
            "snmp_mac_from_fdb",
            "snmp_default_vrf", "snmp_default_vrf_id",
            "dns_sync_enabled", "dns_clear_on_missing", "dns_preserve_if_alive",
            "dns_resolvers",
            "renotify_enabled", "renotify_interval_minutes",
            "escalate_enabled", "escalate_after_minutes",
            "flap_threshold", "flap_window_minutes",
            "auto_clear_flapping", "auto_clear_flapping_after_minutes",
            "fast_lane_max_checks",
            "group_notifications", "group_threshold",
            "root_cause_enabled", "root_cause_hold_seconds", "root_cause_hold_mode",
            "discovery_enabled", "discovery_min_prefix_length",
            "discovery_interval_minutes", "discovery_all_prefixes",
            "cleanup_enabled", "cleanup_after_days",
            "engine_offline_after_minutes",
            "flap_exclude_ip_statuses", "flap_exclude_ip_status_detail",
            "default_engine", "outpost_repo_url", "outpost_repo_token",
            "outpost_repo_token_set", "updated_at",
            "arp_source_devices", "arp_source_devices_detail",
            "spike_factor", "spike_floor_ms", "availability_frame",
            "mac_port_display_limit", "mac_uplink_threshold", "mac_uplink_lldp",
            "mac_retention_days", "snmp_poll_interval_minutes",
            "cert_expiry_alerts_enabled", "cert_expiry_warning_days",
            "cert_expiry_critical_days", "cert_binding_stale_days",
        ]
        read_only_fields = ["updated_at"]
        extra_kwargs = {
            "cert_expiry_warning_days": {"min_value": 1, "max_value": 730},
            "cert_expiry_critical_days": {"min_value": 0, "max_value": 730},
            "cert_binding_stale_days": {"min_value": 1, "max_value": 365},
        }

    def validate(self, attrs):
        attrs = super().validate(attrs)
        now = {f: attrs.get(f, getattr(self.instance, f, None))
               for f in ("cert_expiry_warning_days", "cert_expiry_critical_days")}
        if attrs.keys() & now.keys() and None not in now.values() \
                and now["cert_expiry_critical_days"] > now["cert_expiry_warning_days"]:
            raise serializers.ValidationError(
                {"cert_expiry_critical_days": "Must not be more than the warning."})
        return attrs

    def get_outpost_repo_token_set(self, obj) -> bool:
        return bool((obj.outpost_repo_token or {}).get("token"))

    def get_arp_source_devices_detail(self, obj):
        from api.visible_ips import may_name

        # Everybody may read these settings, so only the devices the reader
        # may view (#637).
        return [
            {"id": str(d.id), "name": d.name}
            for d in obj.arp_source_devices.all().order_by("name")
            if may_name(d, self.context, "device")
        ]

    def to_representation(self, obj):
        data = super().to_representation(obj)
        data["arp_source_devices"] = [d["id"] for d in data["arp_source_devices_detail"]]
        return data

    def update(self, instance, validated_data):
        from api.visible_ips import keep_hidden

        keep_hidden(instance, validated_data, self.context,
                    {"arp_source_devices": ("device", "tenant")})
        return super().update(instance, validated_data)

    def get_skip_ip_status_detail(self, obj):
        return [
            {"id": str(s.id), "name": s.name, "color": s.color, "text_color": s.text_color}
            for s in obj.skip_ip_statuses.all()
        ]

    def get_flap_exclude_ip_status_detail(self, obj):
        return [
            {"id": str(s.id), "name": s.name, "color": s.color, "text_color": s.text_color}
            for s in obj.flap_exclude_ip_statuses.all()
        ]


class AlertSerializer(serializers.ModelSerializer):
    detail = MachineData()
    target_ip = IPMiniSerializer(read_only=True)
    template = TemplateMiniSerializer(read_only=True)
    rule_name = serializers.CharField(source="rule.name", read_only=True, default=None)
    acknowledged = serializers.SerializerMethodField()
    acknowledged_by_name = serializers.SerializerMethodField()
    silenced = serializers.SerializerMethodField()
    root_cause = serializers.SerializerMethodField()
    #: Null for an alert on a watched endpoint, which has no address.
    where = serializers.CharField(read_only=True)
    watched_endpoint = serializers.PrimaryKeyRelatedField(read_only=True)
    #: Whoever acknowledged from an on-call mail, without an account (#245).
    acknowledged_by_contact = serializers.SerializerMethodField()
    oncall = serializers.SerializerMethodField()

    class Meta:
        model = Alert
        fields = [
            "id", "target_ip", "watched_endpoint", "where", "template", "rule_name", "kind", "severity",
            "status", "check_status", "opened_at", "last_status_at",
            "resolved_at", "detail", "acknowledged", "acknowledged_at",
            "acknowledged_by_name", "acknowledged_by_contact", "ack_note", "silenced", "flapping",
            "oncall", "escalated", "notify_count", "notify_state", "notify_after",
            "root_cause",
        ]

    def get_acknowledged(self, obj) -> bool:
        return obj.acknowledged_at is not None

    def get_acknowledged_by_name(self, obj):
        from .alerts import acknowledged_by

        return acknowledged_by(obj, people_now())

    def get_acknowledged_by_contact(self, obj) -> dict | None:
        contact = obj.acknowledged_by_contact if obj.acknowledged_by_contact_id else None
        if contact is None:
            return None
        if people_now().hides(contact):
            return {"id": None, "name": ANOTHER}
        return {"id": str(contact.pk), "name": contact.name}

    def get_oncall(self, obj) -> dict | None:
        """How far the on-call steps are. Worked out once for the whole page."""
        from oncall.alerts_api import outlook_for

        if "oncall_steps" not in self.context:
            page = getattr(self.parent, "instance", None)
            page = page if isinstance(page, list) and obj in page else [obj]
            self.context["oncall_steps"] = outlook_for(self.context.get("request"), page)
        return self.context["oncall_steps"].get(obj.pk)

    def get_silenced(self, obj) -> bool:
        # Set by the view via an annotation/attribute to avoid N+1 silence
        # queries per row; defaults to False when not pre-computed.
        return bool(getattr(obj, "_silenced", False))

    def get_root_cause(self, obj) -> dict | None:
        """The incident explaining this alert (#450) and its root device."""
        rc = obj.root_cause if obj.root_cause_id else None
        if rc is None:
            return None
        return {
            "id": str(rc.id),
            "status": rc.status,
            "device": {"id": str(rc.device_id), "name": rc.device.name},
        }


class RootCauseIncidentSerializer(serializers.ModelSerializer):
    """A root-cause incident (#450): the root device, its lifecycle and
    counts. ``root_alerts`` is the root's own firing alert count."""

    detail = MachineData()
    device = serializers.SerializerMethodField()
    acknowledged = serializers.SerializerMethodField()
    acknowledged_by_name = serializers.SerializerMethodField()
    acknowledged_by_id = PersonId()
    merged_into = serializers.SerializerMethodField()

    class Meta:
        model = RootCauseIncident
        fields = [
            "id", "device", "status", "opened_at", "recovering_since",
            "resolved_at", "announced_at", "recovery_announced_at",
            "explained_count", "already_alerted_count", "reduced_count",
            "merged_into", "acknowledged", "acknowledged_at",
            "acknowledged_by_name", "acknowledged_by_id", "ack_note", "detail",
        ]

    def get_device(self, obj) -> dict:
        return {"id": str(obj.device_id), "name": obj.device.name}

    def get_acknowledged(self, obj) -> bool:
        return obj.acknowledged_at is not None

    def get_acknowledged_by_name(self, obj):
        return people_now().name(obj.acknowledged_by)

    def get_merged_into(self, obj):
        m = obj.merged_into if obj.merged_into_id else None
        if m is None:
            return None
        return {"id": str(m.id), "device": {"id": str(m.device_id), "name": m.device.name}}


class SilenceSerializer(TenantScopedModelSerializer):
    json_texts = ("match_kinds", "match_statuses", "match_tag_slugs")

    match_prefix_cidr = serializers.CharField(
        source="match_prefix.cidr", read_only=True, default=None
    )
    match_ip_address = serializers.CharField(
        source="match_ip.ip_address", read_only=True, default=None
    )
    created_by_name = serializers.SerializerMethodField()
    is_active = serializers.SerializerMethodField()

    class Meta:
        model = Silence
        fields = [
            "id", "reason", "match_kinds", "match_statuses", "match_tag_slugs",
            "match_prefix", "match_prefix_cidr", "match_ip", "match_ip_address",
            "starts_at", "ends_at", "created_by_name", "is_active",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def get_created_by_name(self, obj):
        return people_now().name(obj.created_by)

    def get_is_active(self, obj) -> bool:
        return obj.is_active()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        starts = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        ends = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if starts and ends and ends <= starts:
            raise serializers.ValidationError(
                {"ends_at": "End must be after start."}
            )
        return attrs

    def validate_match_statuses(self, value):
        bad = [s for s in value if s not in ("down", "stale", "degraded")]
        if bad:
            raise serializers.ValidationError(
                f"Only down/stale/degraded apply; got {bad}."
            )
        return value


class PortUtilizationRuleSerializer(serializers.ModelSerializer):
    device = serializers.SerializerMethodField()
    device_type = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    device_type_id = TenantScopedPrimaryKeyRelatedField(
        source="device_type", queryset=DeviceType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=DeviceRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    class Meta:
        model = PortUtilizationRule
        fields = [
            "id", "name", "enabled", "condition", "threshold_pct",
            "device", "device_id", "device_type", "device_type_id",
            "role", "role_id",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_device(self, obj):
        d = obj.device
        return {"id": str(d.id), "name": d.name} if d else None

    def get_device_type(self, obj):
        t = obj.device_type
        return {"id": str(t.id), "name": t.name} if t else None

    def get_role(self, obj):
        r = obj.role
        return {"id": str(r.id), "name": r.name, "color": r.color} if r else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        condition = attrs.get(
            "condition", getattr(self.instance, "condition", None)
        )
        threshold = attrs.get(
            "threshold_pct", getattr(self.instance, "threshold_pct", None)
        )
        if condition in ("above", "below") and threshold is None:
            raise serializers.ValidationError(
                {"threshold_pct": "Required for above/below conditions."}
            )
        if threshold is not None and threshold > 100:
            raise serializers.ValidationError(
                {"threshold_pct": "Must be 0-100."}
            )
        return attrs


class AlertRuleSerializer(TenantScopedModelSerializer):
    json_texts = ("match_kinds", "match_statuses", "match_tag_slugs")

    match_prefix_cidr = serializers.CharField(
        source="match_prefix.cidr", read_only=True, default=None
    )
    alert_count = serializers.SerializerMethodField()

    class Meta:
        model = AlertRule
        fields = [
            "id", "name", "enabled", "weight", "match_kinds", "match_statuses",
            "match_tag_slugs", "match_prefix", "match_prefix_cidr", "severity",
            "alert_count", "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def get_alert_count(self, obj) -> int:
        n = getattr(obj, "firing_n", None)
        if n is not None:
            return n
        return obj.alerts.filter(status="firing").count()

    def validate_match_statuses(self, value):
        bad = [s for s in value if s not in ("down", "stale", "degraded")]
        if bad:
            raise serializers.ValidationError(
                f"Only down/stale/degraded can trigger alerts; got {bad}."
            )
        return value


class OnCallTeamsField(TenantScopedPrimaryKeyRelatedField):
    """On-call teams the caller may view."""

    def get_queryset(self):
        from oncall.api import teams_of

        request = self.context.get("request") if self.context else None
        return super().get_queryset() if request is None else teams_of(request)


class NotificationChannelSerializer(TenantScopedModelSerializer):
    """A notification destination. ``config`` is the transport's plain target
    and is read back. Credentials are write-only and stored encrypted in
    ``secrets``: the webhook ``url`` (webhook/Slack/Teams/Discord) and the
    PagerDuty ``routing_key`` and ``api_key`` are written inside ``config``, the
    Telegram ``bot_token`` as its own field. Reads drop them and report
    ``url_set`` / ``routing_key_set`` / ``api_key_set`` / ``bot_token_set``
    instead - for every caller. The ``region`` of PagerDuty is plain ``config``:
    ``us`` or ``eu``.

    On write a credential key that is present replaces the stored value, an
    empty string clears it, and an absent one keeps it."""

    json_texts = ("on_statuses",)

    # Write-only credential - accepted on create/update, never returned.
    bot_token = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=True
    )
    bot_token_set = serializers.SerializerMethodField()
    url_set = serializers.SerializerMethodField()
    routing_key_set = serializers.SerializerMethodField()
    api_key_set = serializers.SerializerMethodField()
    # What it is limited to, and who is on call for it (#245).
    sites = serializers.SerializerMethodField()
    site_ids = TenantScopedPrimaryKeyRelatedField(
        source="match_sites", queryset=Site.objects.all(), many=True, required=False,
        write_only=True)
    roles = serializers.SerializerMethodField()
    role_ids = TenantScopedPrimaryKeyRelatedField(
        source="match_roles", queryset=DeviceRole.objects.all(), many=True, required=False,
        write_only=True)
    tags = serializers.SerializerMethodField()
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="match_tags", queryset=Tag.objects.all(), many=True, required=False,
        write_only=True)
    oncall_teams = serializers.SerializerMethodField()
    oncall_team_ids = OnCallTeamsField(
        source="oncall_teams", queryset=OnCallTeam.objects.all(), many=True, required=False,
        write_only=True)

    class Meta:
        model = NotificationChannel
        fields = [
            "id", "name", "kind", "config", "on_statuses", "min_severity",
            "enabled", "self_subscribable", "send_status_changes",
            "status_change_mode", "status_change_interval_minutes",
            "status_change_last_run", "match_prefix", "match_ip", "match_device",
            "sites", "site_ids", "roles", "role_ids", "tags", "tag_ids",
            "oncall_teams", "oncall_team_ids", "oncall_turns", "oncall_problems",
            "bot_token", "bot_token_set", "url_set", "routing_key_set", "api_key_set",
            "sync_error", "last_error", "last_error_at", "auto_created", "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "created_at", "updated_at", "status_change_last_run", "auto_created",
            "bot_token_set", "url_set", "routing_key_set", "api_key_set", "sync_error",
            "last_error", "last_error_at",
        ]

    # config validation per transport: which key the channel needs to deliver.
    _URL_KINDS = {"webhook", "slack", "teams", "discord"}
    _ONCALL_KINDS = {"email", "teams", "pagerduty"}
    # Credential keys carried inside ``config`` on write, never on read.
    _CONFIG_SECRETS = NotificationChannel.CONFIG_SECRET_KEYS

    def get_bot_token_set(self, obj) -> bool:
        return obj.secret_set("bot_token")

    @staticmethod
    def _named(rows, *more) -> list[dict]:
        return [{"id": str(o.pk), "name": o.name, **{k: getattr(o, k) for k in more}}
                for o in sorted(rows.all(), key=lambda o: o.name.lower())]

    def get_sites(self, obj) -> list[dict]:
        return self._named(obj.match_sites)

    def get_roles(self, obj) -> list[dict]:
        return self._named(obj.match_roles, "color")

    def get_tags(self, obj) -> list[dict]:
        return self._named(obj.match_tags, "color")

    def get_oncall_teams(self, obj) -> list[dict]:
        return self._named(obj.oncall_teams, "color")

    def get_url_set(self, obj) -> bool:
        return obj.secret_set("url") or bool((obj.config or {}).get("url"))

    def get_routing_key_set(self, obj) -> bool:
        return obj.secret_set("routing_key") or bool(
            (obj.config or {}).get("routing_key")
        )

    def get_api_key_set(self, obj) -> bool:
        return obj.secret_set("api_key")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        config = data.get("config")
        if isinstance(config, dict):
            data["config"] = {
                k: v for k, v in config.items() if k not in self._CONFIG_SECRETS
            }
        return data

    def validate_config(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be an object.")
        for key in self._CONFIG_SECRETS:
            if key in value and not isinstance(value[key], (str, type(None))):
                raise serializers.ValidationError({key: "Must be a string."})
        return value

    def _incoming_secrets(self, attrs) -> dict:
        """Credential changes in this request: ``{key: value}`` where an empty
        value means clear. Absent keys are not in the map."""
        out = {}
        config = attrs.get("config")
        if isinstance(config, dict):
            for key in self._CONFIG_SECRETS:
                if key in config:
                    out[key] = str(config[key] or "").strip()
        if "bot_token" in attrs:
            out["bot_token"] = attrs["bot_token"] or ""
        return out

    def _apply_secrets(self, instance, validated_data) -> dict:
        """Pop the credentials out of ``validated_data`` and return the
        ``secrets`` map to store, pruned to the keys this kind uses."""
        changes = self._incoming_secrets(validated_data)
        validated_data.pop("bot_token", None)
        config = validated_data.get("config")
        if isinstance(config, dict):
            validated_data["config"] = {
                k: v for k, v in config.items() if k not in self._CONFIG_SECRETS
            }
        secrets = {}
        if instance is not None:
            # A legacy row may still carry a credential in config - lift it out
            # before the incoming config replaces that column.
            instance.seal_config_secrets()
            secrets = dict(instance.secrets or {})
        for key, value in changes.items():
            if value:
                secrets[key] = value
            else:
                secrets.pop(key, None)
        kind = validated_data.get("kind", getattr(instance, "kind", None))
        keep = set(NotificationChannel.SECRET_KEYS.get(kind, ()))
        return {k: v for k, v in secrets.items() if k in keep}

    #: The lists the change log doesn't see by itself, and their name in it.
    _LISTS = {"match_sites": "sites", "match_roles": "device roles", "match_tags": "tags",
              "oncall_teams": "on-call teams"}

    def _lists(self, channel) -> dict:
        return {f: ", ".join(o["name"] for o in self._named(getattr(channel, f)))
                for f in self._LISTS}

    def create(self, validated_data):
        secrets = self._apply_secrets(None, validated_data)
        if secrets:
            validated_data["secrets"] = secrets
        with transaction.atomic():
            channel = super().create(validated_data)
            self._log_lists(channel, dict.fromkeys(self._LISTS, ""))
        return channel

    def update(self, instance, validated_data):
        # Set before super().update() so the encrypted column rides the same save.
        instance.secrets = self._apply_secrets(instance, validated_data)
        if "config" in validated_data:
            # Another key or region: whatever went wrong before says nothing now.
            from .pagerduty_sync import forget_errors

            forget_errors(instance)
        before = self._lists(instance)
        with transaction.atomic():
            channel = super().update(instance, validated_data)
            getattr(channel, "_prefetched_objects_cache", {}).clear()
            self._log_lists(channel, before)
        return channel

    def _log_lists(self, channel, before: dict) -> None:
        from audit.bulk import log_field_change

        for name, now in self._lists(channel).items():
            if now != before[name]:
                log_field_change(channel, self._LISTS[name], before[name] or None, now or None)

    def _has_secret(self, attrs, key: str) -> bool:
        """Whether the channel will hold ``key`` after this write."""
        changes = self._incoming_secrets(attrs)
        if key in changes:
            return bool(changes[key])
        inst = self.instance
        if inst is None:
            return False
        return inst.secret_set(key) or bool((inst.config or {}).get(key))

    def validate(self, attrs):
        attrs = super().validate(attrs)
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        config = attrs.get("config", getattr(self.instance, "config", {}) or {})
        if kind in self._URL_KINDS and not self._has_secret(attrs, "url"):
            raise serializers.ValidationError(
                {"config": f"{kind} needs a webhook 'url'."}
            )
        teams = attrs.get("oncall_teams")
        if teams is None:
            teams = list(self.instance.oncall_teams.all()) if self.instance else []
        if teams and kind not in self._ONCALL_KINDS:
            raise serializers.ValidationError(
                {"oncall_team_ids": "Only an email, Microsoft Teams or PagerDuty channel can "
                                    "have on-call teams."})
        if not teams or kind != "teams":
            if attrs.get("oncall_turns"):
                raise serializers.ValidationError(
                    {"oncall_turns": "Only a Microsoft Teams channel with on-call teams "
                                     "can have this."})
            attrs["oncall_turns"] = False
        if kind == "email" and not config.get("recipients") and not teams:
            raise serializers.ValidationError(
                {"config": "email needs a 'recipients' list, or an on-call team."}
            )
        if kind == "pagerduty" and not self._has_secret(attrs, "routing_key"):
            raise serializers.ValidationError(
                {"config": "pagerduty needs an Events v2 'routing_key'."}
            )
        if kind == "pagerduty":
            self._validate_pagerduty(attrs)
        if kind == "telegram":
            self._validate_telegram(attrs, config)
        scopes = [
            attrs.get(f, getattr(self.instance, f, None))
            for f in ("match_prefix", "match_ip", "match_device")
        ]
        if sum(1 for s in scopes if s) > 1:
            raise serializers.ValidationError(
                "Scope to at most one of subnet, IP or device."
            )
        return attrs

    def _validate_pagerduty(self, attrs) -> None:
        from .pagerduty import REGIONS

        for key, said in (("routing_key", "integration key"), ("api_key", "API key")):
            # It goes into a header. The value itself is never in the answer.
            if not re.fullmatch(r"[!-~]*", self._incoming_secrets(attrs).get(key, "")):
                raise serializers.ValidationError(
                    {"config": f"The {said} has a character that no key has. Copy it again."})
        if "config" not in attrs:
            return
        stored = (getattr(self.instance, "config", None) or {}).get("region")
        region = attrs["config"].get("region") or stored or "us"
        if region not in REGIONS:
            raise serializers.ValidationError({"config": "'region' must be us or eu."})
        attrs["config"] = {**attrs["config"], "region": region}

    def _validate_telegram(self, attrs, config) -> None:
        """Telegram is not URL-based: it needs a bot token (write-only, kept in
        ``secrets``) plus the numeric chat ID, and optionally a topic/thread ID
        for a group with Topics enabled."""
        if not str(config.get("chat_id") or "").strip():
            raise serializers.ValidationError(
                {"config": "telegram needs a 'chat_id'."}
            )
        thread = config.get("message_thread_id")
        if thread not in (None, ""):
            try:
                int(thread)
            except (TypeError, ValueError):
                raise serializers.ValidationError(
                    {"config": "telegram 'message_thread_id' must be a number."}
                ) from None
        token = attrs.get("bot_token")
        stored = (getattr(self.instance, "secrets", None) or {}).get("bot_token")
        # Blank means "clear it"; omitted on update means "keep what's stored".
        if not token and (token == "" or not stored):
            raise serializers.ValidationError(
                {"bot_token": "Required for a Telegram channel."}
            )


class NotificationSubscriptionSerializer(TenantScopedModelSerializer):
    channel_name = serializers.CharField(source="channel.name", read_only=True)
    user = PeopleField(allow_null=True, default=None)
    user_username = PersonName(source="user")
    group_name = serializers.CharField(
        source="group.name", read_only=True, default=None
    )
    user_avatar = serializers.SerializerMethodField()

    class Meta:
        model = NotificationSubscription
        fields = [
            "id", "channel", "channel_name", "user", "user_username", "user_avatar",
            "group", "group_name", "mandatory", "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def get_user_avatar(self, obj) -> dict | None:
        return people_now().avatar(obj.user)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        user = attrs.get("user", getattr(self.instance, "user", None))
        group = attrs.get("group", getattr(self.instance, "group", None))
        if bool(user) == bool(group):
            raise serializers.ValidationError(
                "Set exactly one of user or group."
            )
        return attrs


class MonitoringGapSerializer(serializers.ModelSerializer):
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = MonitoringGap
        fields = ["id", "starts_at", "ends_at", "by_hand", "reason", "why", "created_by_name"]
        read_only_fields = ["id", "by_hand", "why"]
        extra_kwargs = {"ends_at": {"required": True, "allow_null": False},
                        "reason": {"required": True, "allow_blank": False}}

    def get_created_by_name(self, obj) -> str | None:
        return obj.created_by.get_username() if obj.created_by else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from django.conf import settings

        now = timezone.now()
        if attrs["ends_at"] <= attrs["starts_at"]:
            raise serializers.ValidationError({"ends_at": "It ends before it starts."})
        if attrs["ends_at"] > now:
            raise serializers.ValidationError({"ends_at": "It has to be over."})
        # The stored figures are written again from the results of that time.
        days = max(1, min(int(settings.MONITORING_RESULT_RETENTION_DAYS), 28) - 1)
        if attrs["starts_at"] < now - timedelta(days=days):
            raise serializers.ValidationError(
                {"starts_at": f"Results are kept for a while only: at most {days} days back."})
        return attrs


class MonitoringEngineSerializer(serializers.ModelSerializer):
    """A monitoring engine - the built-in ``local`` or a remote **Outpost**.

    The auth token is never read back; the API exposes only ``token_set`` (and
    the one-time value from the ``enroll`` action).

    ``kind`` is set on create and immutable after: an Outpost and a driver-backed
    engine are different things, and a bound engine changing kind underneath its
    sites would silently repoint everything. ``local`` is the built-in singleton
    and is never created here.
    """

    slug = serializers.SlugField(required=False, allow_blank=True)
    token_set = serializers.BooleanField(read_only=True)
    is_local = serializers.BooleanField(read_only=True)
    ssh_configured = serializers.BooleanField(read_only=True)
    # Write-only - the credential is never serialised back out.
    ssh_credential = JSONObjectField(write_only=True, required=False, texts=True)
    binding_count = serializers.SerializerMethodField()
    check_count = serializers.SerializerMethodField()

    def validate_kind(self, value):
        """``remote``, or a kind some driver has registered.

        Validated against the registry rather than an enum so an app or plugin
        that registers an engine kind becomes selectable without a migration -
        the same rule DeploymentSettings.secrets_provider follows.
        """
        from monitoring.engine_drivers import driver_kinds

        value = (value or "").strip() or MonitoringEngine.REMOTE
        allowed = {MonitoringEngine.REMOTE} | driver_kinds()
        if value not in allowed:
            raise serializers.ValidationError(
                f"Unknown engine kind '{value}'. Available: "
                + ", ".join(sorted(allowed))
            )
        return value

    class Meta:
        model = MonitoringEngine
        fields = [
            "id", "name", "slug", "description", "kind", "transport", "enabled",
            "token_set", "is_local", "poll_interval_seconds", "auto_update",
            "ssh_host", "ssh_port", "ssh_user", "ssh_credential",
            "ssh_host_key", "ssh_configured",
            "dns_resolve_locally", "dns_resolvers",
            "last_seen_at", "stale_since", "agent_version", "agent_hostname", "agent_ip",
            "agent_capabilities",
            "binding_count", "check_count", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "token_set", "is_local", "ssh_configured",
            "last_seen_at", "stale_since", "agent_version", "agent_hostname", "agent_ip",
            "agent_capabilities",
            "created_at", "updated_at",
        ]

    def validate_dns_resolvers(self, value):
        return MonitoringSettingsSerializer().validate_dns_resolvers(value)

    def get_binding_count(self, obj) -> int:
        return obj.bindings.count()

    def _keep_password_home(self, attrs):
        """A private key never leaves Danbyte; a password is sent to the host
        that answers. Moving the host, or giving up the pinned host key, needs
        it typed again."""
        old = self.instance
        pinned = old is not None and (old.ssh_host_key or "").strip()
        repinned = pinned and "ssh_host_key" in attrs and (
            (attrs["ssh_host_key"] or "").strip() != pinned)
        # A credential in the request replaces the stored one whole.
        given = attrs.get("ssh_credential") is not None
        stored = old is not None and (old.ssh_credential or {}).get("password")
        require_again("ssh_credential", old, attrs, given=given, stored=stored,
                      address=("ssh_host", "ssh_port"))
        if repinned and stored and not given:
            raise serializers.ValidationError(
                {"ssh_credential": KEY_CHANGED}
            )

    def get_check_count(self, obj) -> int:
        return obj.check_states.count()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not attrs.get("slug") and attrs.get("name"):
            attrs["slug"] = slugify(attrs["name"])
        # An Outpost and a driver-backed engine are different things, and a
        # bound engine changing kind underneath its sites would repoint every
        # one of them silently.
        if self.instance and "kind" in attrs and attrs["kind"] != self.instance.kind:
            raise serializers.ValidationError(
                {"kind": "An engine's kind cannot change - create a new one "
                         "and move its bindings."}
            )
        self._keep_password_home(attrs)
        return attrs


class EngineBindingSerializer(serializers.Serializer):
    """Read/write the engine bound to one site/location/prefix.

    ``engine_id`` null clears the binding (→ inherit).
    """

    scope = serializers.ChoiceField(choices=["site", "location", "prefix"])
    object_id = serializers.UUIDField()
    engine_id = serializers.UUIDField(required=False, allow_null=True)


class OutpostReleaseSerializer(serializers.ModelSerializer):
    """A stored Outpost build. The artifact is write-only (upload); reads expose
    only whether it's present - downloads go through the auth'd endpoint."""

    has_artifact = serializers.SerializerMethodField()
    artifact = serializers.FileField(write_only=True, required=False)

    class Meta:
        model = OutpostRelease
        fields = [
            "id", "version", "source", "artifact", "has_artifact",
            "git_url", "git_ref", "description", "is_default", "size_bytes",
            "created_at",
        ]
        read_only_fields = ["id", "size_bytes", "created_at"]

    def get_has_artifact(self, obj) -> bool:
        return bool(obj.artifact)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        source = attrs.get("source", getattr(self.instance, "source", "file"))
        if source == "git":
            url = attrs.get("git_url") or getattr(self.instance, "git_url", "")
            if not url:
                raise serializers.ValidationError(
                    {"git_url": "A git URL is required for a git release."}
                )
        elif not attrs.get("artifact") and not (
            self.instance and self.instance.artifact
        ):
            raise serializers.ValidationError(
                {"artifact": "Upload a build file for a file release."}
            )
        return attrs


class WatchedEndpointSerializer(serializers.ModelSerializer):
    """A bare TLS endpoint (host:port + SNI) watched on a schedule - no device
    required. Poll state is read-only; the poller stamps it."""

    last_certificate_fingerprint = serializers.CharField(
        source="last_certificate.fingerprint_sha256", read_only=True, default=None
    )
    last_certificate_subject_cn = serializers.CharField(
        source="last_certificate.subject_cn", read_only=True, default=None
    )

    class Meta:
        model = WatchedEndpoint
        fields = [
            "id", "host", "port", "server_name", "interval_seconds", "enabled",
            "allow_self_signed",
            "last_run_at", "last_read_at", "last_status", "last_detail",
            "last_certificate", "last_certificate_fingerprint",
            "last_certificate_subject_cn",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "last_run_at", "last_read_at", "last_status", "last_detail",
            "last_certificate", "last_certificate_fingerprint",
            "last_certificate_subject_cn",
            "created_at", "updated_at",
        ]

    def validate_port(self, value):
        if not (1 <= int(value) <= 65535):
            raise serializers.ValidationError("Port must be 1–65535.")
        return value

    def validate_host(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Host is required.")
        return value

    def update(self, instance, validated_data):
        place = ("host", "port", "server_name")
        if any(validated_data.get(f, getattr(instance, f)) != getattr(instance, f) for f in place):
            # Another place: what was read at the old one says nothing about it.
            for f in ("last_run_at", "last_read_at", "last_certificate"):
                setattr(instance, f, None)
            instance.last_status, instance.last_detail = "", {}
        return super().update(instance, validated_data)
