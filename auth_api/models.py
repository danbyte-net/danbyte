"""User accounts + role-based permissions.

Django's built-in ``User`` carries identity (username, password, email);
``UserProfile`` extends it with the things Danbyte needs:

  * ``role`` - one of ``reader`` / ``admin`` / ``custom``.
  * ``permissions`` - explicit perm slug list, used when role == "custom".
  * ``current_tenant`` - last-used tenant in the sidebar switcher, persisted
    so the user lands on the same tenant after re-login.

The permission registry lives in :mod:`auth_api.permissions`. Reader gets
view-only perms; admin gets everything; custom gets whatever sits in
``permissions``.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils.functional import cached_property

from core.models import TimestampedModel
from monitoring.secrets import EncryptedJSONField

from . import write_modes


def avatar_upload_to(instance, filename) -> str:
    """A random name: the file is reachable only by its path, so the path
    must not be guessable from the user."""
    return f"avatars/{uuid.uuid4().hex}.webp"


class UserProfile(TimestampedModel):
    ROLE_CHOICES = [
        ("reader", "Reader - view only"),
        ("admin", "Admin - full access"),
        ("custom", "Custom - pick permissions"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    role = models.CharField(
        max_length=16, choices=ROLE_CHOICES, default="reader",
        help_text=("Reader can only view data. Admin can do everything. "
                   "Custom uses the per-permission list below."),
    )
    permissions = models.JSONField(
        default=list, blank=True,
        help_text="Permission slugs granted to this user when role = custom.",
    )
    current_tenant = models.ForeignKey(
        "core.Tenant",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="active_users",
    )
    tenants = models.ManyToManyField(
        "core.Tenant",
        blank=True,
        related_name="users",
        help_text=("Tenants this user can switch to and operate within. "
                   "Admins and superusers ignore this list - they see every "
                   "tenant. Empty list on a reader/custom user means no "
                   "tenant access at all."),
    )
    # Where the working site starts (auth_api.working_site) when a session
    # opens in this site's tenant. A display filter, never a permission: it
    # is checked against the user's grants each time it is read.
    home_site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    prefs = models.JSONField(
        default=dict, blank=True,
        help_text=("Free-form user preferences blob (theme, density, default "
                   "page size, confirm-before-delete, etc.). The settings page "
                   "writes here; UI code reads via auth_api.user_prefs.get()."),
    )

    # The time zone their browser had last, as /api/me/ was told: overwritten,
    # never a history. Mails and bell messages to them are written in it
    # (auth_api.user_prefs.datetime_prefs).
    browser_timezone = models.CharField(
        max_length=64, blank=True, default="", db_default="")

    # ─── Auth source + MFA ──────────────────────────────────────────────
    AUTH_SOURCE_CHOICES = [
        ("local", "Local"), ("ldap", "LDAP"), ("sso", "SSO"),
    ]
    auth_source = models.CharField(
        max_length=8, choices=AUTH_SOURCE_CHOICES, default="local",
        help_text="Where this account authenticates. LDAP/SSO accounts are "
                  "auto-provisioned on first login.",
    )
    # Stable SSO identity binding. A login is matched to this account by
    # (sso_provider, sso_subject) - the IdP's immutable subject (SAML NameID /
    # OIDC sub) - never by a mutable email an IdP could assert to hijack another
    # account. See auth_api/sso.py resolve_user.
    sso_provider = models.ForeignKey(
        "auth_api.IdentityProvider", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    sso_subject = models.CharField(max_length=255, blank=True, default="")
    # Ownership anchor for per-tenant directories: the tenant whose directory
    # this LDAP account belongs to. NULL = deployment directory (or a local
    # account). A tenant directory may only ever bind accounts it owns - the
    # guard that stops a tenant-configured directory impersonating local,
    # deployment-LDAP, or other-tenant users (see auth_api/ldap.py).
    ldap_source_tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    require_mfa = models.BooleanField(
        default=False,
        help_text="Force a second factor (email code or authenticator) at login.",
    )
    mfa_email = models.BooleanField(
        default=True,
        help_text="Allow email one-time codes as a second factor.",
    )
    mfa_totp_confirmed = models.BooleanField(
        default=False,
        help_text="The user has set up and verified an authenticator app.",
    )
    # TOTP secret lives in a separate encrypted column.
    secrets = EncryptedJSONField(
        default=dict, blank=True,
        help_text="Encrypted-at-rest blob - currently the TOTP secret.",
    )
    # Time step of the last accepted authenticator code. A code is accepted
    # once: anything at or before this step is refused, so a code seen over a
    # shoulder or in a log can't be replayed inside its window.
    totp_last_used_step = models.BigIntegerField(null=True, blank=True, editable=False)

    # ─── Avatar ─────────────────────────────────────────────────────────
    # A 256px square WebP re-encoded on upload (auth_api.avatars), under a
    # random name in media/avatars/, served only to signed-in users. Blank =
    # initials on the colour below.
    avatar = models.FileField(
        upload_to=avatar_upload_to, max_length=255, blank=True,
        default="", db_default="",
    )
    # A key of auth_api.avatars.PALETTE; blank = derived from the user id.
    avatar_color = models.CharField(
        max_length=16, blank=True, default="", db_default="",
    )

    # ─── Working hours ──────────────────────────────────────────────────
    # What the person says themselves, in the shape contacts use
    # (api.business_hours). Where a contact is linked to the account, that
    # contact's hours are the ones shown (auth_api.working_hours).
    working_hours = models.JSONField(default=dict, blank=True, db_default={})
    working_hours_tz = models.CharField(
        max_length=63, blank=True, default="", db_default="",
    )

    class Meta:
        ordering = ["user__username"]
        constraints = [
            # One Danbyte account per (provider, subject); the partial condition
            # keeps the many local/LDAP accounts (blank subject) unconstrained.
            models.UniqueConstraint(
                fields=["sso_provider", "sso_subject"],
                condition=models.Q(sso_subject__gt=""),
                name="uniq_sso_provider_subject",
            ),
        ]

    def __str__(self) -> str:
        return self.user.get_username()


class LastSeen(models.Model):
    """When a person last used Danbyte: one time, overwritten, at most once a
    minute (auth_api.last_seen). A table of its own, so no copy of it ends up
    in a change log entry or an edit's version."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True,
        related_name="last_seen",
    )
    at = models.DateTimeField()

    class Meta:
        verbose_name = "last seen"
        verbose_name_plural = "last seen"

    def __str__(self) -> str:
        return f"{self.user_id}: {self.at}"


class GroupProfile(TimestampedModel):
    """Sidecar for Django ``auth.Group`` - a description + a built-in flag so the
    seeded Administrator / Operator / Read-only groups can't be deleted."""

    group = models.OneToOneField(
        "auth.Group", on_delete=models.CASCADE, related_name="profile"
    )
    description = models.TextField(blank=True, default="")
    built_in = models.BooleanField(default=False)

    class Meta:
        ordering = ["group__name"]

    def __str__(self) -> str:
        return self.group.name


class GroupStartDashboard(TimestampedModel):
    """The dashboard a group's members start on, in one tenant.

    A sidecar like :class:`GroupProfile`, but one per tenant: groups are
    deployment-wide and dashboards belong to a tenant. Either a built-in
    dashboard by its name in ``core.builtin_dashboards`` or a named one. It
    only says where ``/`` starts and gives nobody access: it is followed while
    the dashboard is shared with the group (``core.dashboards``).
    """

    group = models.ForeignKey(
        "auth.Group", on_delete=models.CASCADE, related_name="start_dashboards"
    )
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="group_start_dashboards"
    )
    built_in = models.CharField(max_length=32, blank=True, default="")
    dashboard = models.ForeignKey(
        "core.Dashboard", on_delete=models.CASCADE, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        verbose_name = "group starting dashboard"
        verbose_name_plural = "group starting dashboards"
        ordering = ["group__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["group", "tenant"], name="uniq_group_start_dashboard"
            ),
            models.CheckConstraint(
                condition=(
                    (models.Q(dashboard__isnull=True) & ~models.Q(built_in=""))
                    | models.Q(dashboard__isnull=False, built_in="")
                ),
                name="group_start_dashboard_one_kind",
            ),
        ]

    def __str__(self) -> str:
        return self.group.name


class SiteAccessGroup(TimestampedModel):
    """A group made by the local IT setup (``auth_api.site_access``): the group
    of one site, or the tenant's Head office when ``site`` is null.

    Groups are deployment-wide and found again by this row, never by name: two
    tenants may each have a site "North", and a group somebody made by hand may
    already be called "North IT". It gives nobody access; the grants do.
    """

    group = models.OneToOneField(
        "auth.Group", on_delete=models.CASCADE, related_name="site_access"
    )
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="site_access_groups"
    )
    # CASCADE, not SET_NULL: a deleted site's group must not read as Head office.
    site = models.ForeignKey(
        "api.Site", on_delete=models.CASCADE, null=True, blank=True,
        related_name="access_groups",
    )

    class Meta:
        verbose_name = "site access group"
        verbose_name_plural = "site access groups"
        ordering = ["group__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "site"], nulls_distinct=False,
                name="uniq_site_access_group",
            ),
        ]

    def __str__(self) -> str:
        return self.group.name


class ObjectPermission(TimestampedModel):
    """A grant: a set of *actions* over a set of *object types*,
    optionally narrowed by *constraints* (a queryset filter) and scoped to
    specific *tenants*, assigned to *groups* and/or *users*.

    Semantics (grants only - there are no deny rules): a user's effective
    actions for an object type are the union across every enabled permission
    that applies to them (directly or via a group) in the active tenant. The
    ``constraints`` then limit *which rows* - multiple permissions OR together.
    """

    id = models.UUIDField(primary_key=True, editable=False, default=__import__("uuid").uuid4)
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, default="")
    enabled = models.BooleanField(default=True)

    object_types = models.JSONField(
        default=list,
        help_text='Object-type slugs this permission covers (see object_types '
                  'registry). "*" = every type except user, group and '
                  'objectpermission, which must be named.',
    )
    actions = models.JSONField(
        default=list,
        help_text="Subset of [view, add, change, delete, connect, reveal].",
    )
    constraints = models.JSONField(
        null=True, blank=True,
        help_text="Queryset filter limiting which rows. A dict, or a list of "
                  "dicts OR'd together. Null/empty = all rows.",
    )

    tenants = models.ManyToManyField(
        "core.Tenant", blank=True, related_name="object_permissions",
        help_text="Tenants this permission applies within. Empty = every tenant "
                  "the user can access.",
    )
    sites = models.ManyToManyField(
        "api.Site", blank=True, related_name="object_permissions",
        help_text="Sites this permission is scoped to. Empty = all sites. Only "
                  "object types with a site (device, prefix, IP, rack, …) are "
                  "narrowed; types without a site ignore it.",
    )
    groups = models.ManyToManyField(
        "auth.Group", blank=True, related_name="object_permissions"
    )
    users = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="object_permissions"
    )

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class UserPreference(TimestampedModel):
    """Per-user, per-table UI state - column order, hidden columns, ...

    A row with ``user=NULL`` is the *tenant default* that admins can publish
    for everyone. The lookup order in :func:`auth_api.column_prefs.get_pref`
    is:

      1. The signed-in user's row for ``(user, tenant, table_id)``.
      2. The tenant's default row for ``(NULL, tenant, table_id)``.
      3. Fall back to the JS's column-discovery (no overrides applied).

    ``data`` is a JSON blob - for the column manager it carries
    ``{"order": ["status", "tags", …], "hidden": ["created", …]}`` - but the
    same model can hold any other small per-table UI preference (sort, page
    size) later without a schema change.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="preferences",
        null=True, blank=True,
        help_text="NULL = this row is a tenant-wide default published by an admin.",
    )
    tenant = models.ForeignKey(
        "core.Tenant",
        on_delete=models.CASCADE,
        related_name="user_preferences",
    )
    table_id = models.CharField(
        max_length=64,
        help_text="The data-cols-table-id slug, e.g. 'prefix-ips'.",
    )
    data = models.JSONField(default=dict, blank=True)
    forced = models.BooleanField(
        default=False,
        help_text=("Only meaningful on a tenant-default row (user=NULL). When "
                   "True the layout is locked: users can't override it, their "
                   "own row is ignored, and the UI disables the column "
                   "controls. Ignored on a per-user row."),
    )

    class Meta:
        ordering = ["table_id", "user_id"]
        constraints = [
            # nulls_distinct=False so the unique applies to the tenant default
            # too - at most one default per (tenant, table_id).
            models.UniqueConstraint(
                fields=["user", "tenant", "table_id"],
                nulls_distinct=False,
                name="uniq_pref_user_tenant_table",
            ),
        ]

    def __str__(self) -> str:
        scope = self.user.get_username() if self.user_id else f"default·{self.tenant.slug}"
        return f"{scope}·{self.table_id}"


class LayoutPreset(TimestampedModel):
    """A named set of table column layouts an administrator shares as the
    default for users, groups or the whole tenant.

    ``layouts`` maps a table id (``lib/tables.ts``) to the same shape a
    :class:`UserPreference` row stores: ``{"order": [...], "hidden": [...],
    "pinned": [...]}``. A preset is a *default*: a user's own saved layout for
    a table still wins (see ``column_prefs._effective_pref`` for the order).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="layout_presets"
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="", db_default="")
    layouts = models.JSONField(default=dict, blank=True, db_default={})
    everyone = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Applies to every member of the tenant.",
    )
    weight = models.PositiveSmallIntegerField(
        default=100,
        db_default=100,
        help_text="Lower wins when two presets at the same level cover a table.",
    )
    users = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="layout_presets"
    )
    groups = models.ManyToManyField(
        "auth.Group", blank=True, related_name="layout_presets"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["weight", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_layout_preset_tenant_name"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class LDAPGroupMapping(TimestampedModel):
    """Links a directory group (by DN) to a Danbyte ``auth.Group``. On each LDAP
    login a user's Danbyte group membership is re-synced from the directory
    groups they belong to, via these mappings - so all the existing
    ``ObjectPermission`` machinery (tenant scope, constraints, built-in roles)
    applies unchanged. Only *mapped* directory groups grant anything; unmapped
    ones are ignored, so the directory can't accidentally widen access."""

    ldap_group_dn = models.CharField(
        max_length=512,
        help_text="Full DN of the directory group, e.g. "
                  "CN=Network Admins,OU=Groups,DC=acme,DC=local.",
    )
    ldap_group_cn = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Common name, for display only.",
    )
    group = models.ForeignKey(
        "auth.Group", on_delete=models.CASCADE, related_name="ldap_mappings",
        help_text="The Danbyte group whose permissions members receive.",
    )
    # NULL = a deployment-directory mapping (today's behavior). Set = the
    # mapping belongs to that tenant's own directory and applies only to
    # logins routed through it (core.effective_settings.ldap_directory_chain).
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE,
        null=True, blank=True, related_name="ldap_group_mappings",
    )
    # Members of the directory group become superusers at login - the same
    # switch an SSO mapping has. Deployment-directory mappings only: superuser
    # is global, so a tenant directory must never mint one. Grant-only: the
    # flag is never cleared by a login.
    grants_superuser = models.BooleanField(default=False)

    class Meta:
        ordering = ["ldap_group_cn", "ldap_group_dn"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "ldap_group_dn"],
                name="uniq_ldap_mapping_tenant_dn",
                nulls_distinct=False,
            )
        ]

    def __str__(self) -> str:
        return f"{self.ldap_group_cn or self.ldap_group_dn} → {self.group.name}"


class IdentityProvider(TimestampedModel):
    """A configured single-sign-on identity provider - OIDC or SAML.

    Mirrors the LDAP config pattern: deployment-wide when ``tenant`` is NULL, or
    scoped to one tenant. On login Danbyte matches (or, when ``jit_provisioning``
    is on, creates) the user and re-syncs their Danbyte group membership from the
    IdP's asserted groups via :class:`SsoGroupMapping` - so all existing
    ``ObjectPermission`` machinery applies unchanged. Only *mapped* IdP groups
    grant anything; unmapped ones are ignored.
    """

    class Protocol(models.TextChoices):
        OIDC = "oidc", "OpenID Connect"
        SAML = "saml", "SAML 2.0"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120, help_text="Shown on the login button.")
    slug = models.SlugField(
        max_length=64, unique=True,
        help_text="URL-safe id used in the callback path; stable once created.",
    )
    protocol = models.CharField(max_length=8, choices=Protocol.choices)
    enabled = models.BooleanField(default=True)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, null=True, blank=True,
        related_name="identity_providers",
        help_text="NULL = available to everyone (deployment-wide).",
    )

    # ── OIDC ────────────────────────────────────────────────────────────
    oidc_issuer = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Issuer URL; its /.well-known/openid-configuration is read. "
        "For Entra: https://login.microsoftonline.com/<tenant-id>/v2.0",
    )
    oidc_client_id = models.CharField(max_length=255, blank=True, default="")
    oidc_scopes = models.CharField(
        max_length=255, blank=True, default="openid email profile",
    )

    # ── SAML (Phase B) ──────────────────────────────────────────────────
    saml_idp_entity_id = models.CharField(max_length=255, blank=True, default="")
    saml_idp_sso_url = models.CharField(max_length=255, blank=True, default="")
    saml_idp_x509 = models.TextField(blank=True, default="")
    # Optional IdP metadata (federation) URL. When set, Danbyte fetches the
    # entity id, SSO URL, and signing cert(s) from it - rotation-proof, no manual
    # cert picking. Reaches the IdP directly (cloud → internet, on-prem → LAN);
    # leave blank on fully offline installs and paste the cert instead.
    saml_idp_metadata_url = models.CharField(max_length=500, blank=True, default="")

    # ── Claim / attribute mapping ───────────────────────────────────────
    claim_email = models.CharField(max_length=64, blank=True, default="email")
    claim_username = models.CharField(
        max_length=64, blank=True, default="preferred_username"
    )
    claim_first_name = models.CharField(
        max_length=64, blank=True, default="given_name"
    )
    claim_last_name = models.CharField(max_length=64, blank=True, default="family_name")
    claim_groups = models.CharField(max_length=64, blank=True, default="groups")

    # ── Provisioning ────────────────────────────────────────────────────
    jit_provisioning = models.BooleanField(
        default=True,
        help_text="Create users on first login. Off = only pre-created users "
        "may sign in; unknown users are refused.",
    )
    default_tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Tenant a JIT-created user is granted access to. Defaults to "
        "this provider's tenant when it is tenant-scoped.",
    )
    default_group = models.ForeignKey(
        "auth.Group", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Baseline Danbyte group every user of this provider gets on "
        "login (in addition to any group mappings), so a new SSO user isn't "
        "left with no access. Leave empty to grant nothing but the mappings.",
    )

    # Client secret (OIDC) lives here Fernet-encrypted, never serialised back.
    secrets = EncryptedJSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def client_secret(self) -> str:
        return (self.secrets or {}).get("client_secret", "")

    def provisioning_tenant(self):
        """Where a JIT user lands: the explicit default, else the provider's own
        tenant (for a tenant-scoped provider)."""
        return self.default_tenant or self.tenant


class SsoGroupMapping(TimestampedModel):
    """Maps an IdP group/role value to a Danbyte ``auth.Group`` - the SSO analog
    of :class:`LDAPGroupMapping`. On each login the user's Danbyte groups are
    re-synced from the mapped set; unmapped IdP groups grant nothing."""

    provider = models.ForeignKey(
        IdentityProvider, on_delete=models.CASCADE, related_name="group_mappings"
    )
    idp_group = models.CharField(
        max_length=512,
        help_text="The group/role value the IdP asserts (name or object id).",
    )
    group = models.ForeignKey(
        "auth.Group", on_delete=models.CASCADE, related_name="sso_mappings",
        help_text="The Danbyte group whose permissions members receive.",
    )
    grants_superuser = models.BooleanField(
        default=False,
        help_text="Members of this IdP group become Danbyte superusers on "
                  "login. Grant-only: removal from the group never strips the "
                  "flag - revoke manually on the user. Ignored (with a log "
                  "warning) on tenant-scoped providers.",
    )

    class Meta:
        ordering = ["idp_group"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "idp_group"],
                name="uniq_sso_mapping_provider_group",
            )
        ]

    def __str__(self) -> str:
        return f"{self.idp_group} → {self.group.name}"


class SamlLoginState(models.Model):
    """One row per outstanding SP-initiated SAML AuthnRequest. The ACS looks the
    row up by the response's ``InResponseTo`` and consumes it - enforcing that a
    response is *solicited* (we issued the request) and *single-use* (replay
    protection). Lives in the DB, not the session, because the IdP's ACS POST is
    cross-site and the ``SameSite=Lax`` session cookie doesn't ride along."""

    request_id = models.CharField(max_length=100, primary_key=True)
    provider = models.ForeignKey(
        IdentityProvider, on_delete=models.CASCADE, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    # A request that only confirms it is still the same person (auth_api.prove):
    # its answer never signs anybody in. ``proof_at`` is when it did confirm.
    proof_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
        related_name="+")
    proof_at = models.DateTimeField(null=True, blank=True)
    # Hash of the ticket the answering browser got; the one that asked hands it in.
    proof_ticket = models.CharField(max_length=64, blank=True, default="", db_default="")

    class Meta:
        indexes = [models.Index(fields=["created_at"])]

    def __str__(self) -> str:
        return self.request_id


class ApiToken(TimestampedModel):
    """A long-lived, revocable API key for non-interactive callers (Ansible/AWX,
    scripts). Authenticates as ``user`` and is scoped to one ``tenant``, so the
    runner reaches the inventory/render endpoints without a session cookie. Only
    the SHA-256 hash is stored - the full key is shown once at creation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="api_tokens",
    )
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="api_tokens"
    )
    name = models.CharField(max_length=128)
    key_hash = models.CharField(max_length=64, unique=True, db_index=True)
    prefix = models.CharField(max_length=16, help_text="First chars, for display.")
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    # ``read`` refuses every unsafe method at the authentication layer, so it
    # holds for every view regardless of its own permission classes; ``propose``
    # lets a write only into a change set (planning.proposing). What counts is
    # ``mode``: the tenant may allow less.
    scope = models.CharField(max_length=8, choices=write_modes.CHOICES, default="full")
    # ``run`` tokens are minted by the platform for one script run: hidden from
    # the owner's token list, short-lived, purged once expired.
    kind = models.CharField(
        max_length=8,
        choices=[("user", "User"), ("run", "Run")],
        default="user",
    )
    # The script run a ``run`` token was made for.
    run_id = models.UUIDField(null=True, blank=True)
    #: May answer ``reveal`` and its like (auth_api.prove): set by somebody who
    #: may reveal, after proving it's them. Counts only while it writes live and
    #: the install allows it.
    reads_secrets = models.BooleanField(default=False, db_default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.prefix}…)"

    @cached_property
    def mode(self) -> str:
        """``full``, ``propose`` or ``read``: its scope, or less when the tenant
        allows less."""
        kind = "script" if self.kind == "run" else "token"
        return write_modes.lowest(self.scope, write_modes.cap(self.tenant_id, kind))

    @property
    def read_only(self) -> bool:
        return self.mode == write_modes.READ

    @property
    def is_expired(self) -> bool:
        from django.utils import timezone

        return bool(self.expires_at and self.expires_at < timezone.now())


def generate_api_key() -> str:
    import secrets

    return "dbt_" + secrets.token_hex(24)


def hash_api_key(key: str) -> str:
    import hashlib

    return hashlib.sha256(key.encode()).hexdigest()


# Public read-only share links (model lives in its own module for clarity).
