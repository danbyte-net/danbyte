import copy
import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from taggit.managers import TaggableManager
from taggit.models import GenericUUIDTaggedItemBase, TagBase

from core.tag_manager import TagsManager
from monitoring.secrets import EncryptedJSONField

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate_hex_color(value):
    if value in (None, ""):
        return
    if not HEX_COLOR_RE.match(value):
        raise ValidationError(f"'{value}' must be a 7-char hex like #10b981")


class Tag(TagBase):
    """User-defined tag, optionally colored - and tenant-scoped.

    Colorless tags render as neutral zinc badges. Colored tags render as solid
    badges with white or black text picked from the color's perceived luminance.

    ``tenant`` scopes the tag: taggit's TagBase is one global table, which
    leaked every tenant's tag names to every other tenant. NULL tenant =
    legacy/deployment-global (visible to all, writable by superusers only).
    ``name``/``slug`` are therefore unique per tenant, not globally -
    TagBase's slug-collision retry keys off IntegrityError, so it keeps
    working against the composite constraints. ``owning_site`` makes a tag
    local to one site under enhanced site separation (NULL = tenant-global).
    """

    # Override TagBase's globally-unique columns; uniqueness moves to the
    # per-tenant constraints below.
    name = models.CharField(max_length=100, unique=False)
    slug = models.SlugField(max_length=100, unique=False)
    tenant = models.ForeignKey(
        "core.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="tags",
    )
    owning_site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )
    color = models.CharField(
        max_length=7,
        blank=True,
        default="",
        validators=[validate_hex_color],
        help_text="Optional 7-char hex like #10b981. Leave empty for an uncolored tag.",
    )

    class Meta:
        verbose_name = "Tag"
        verbose_name_plural = "Tags"
        ordering = ["name"]
        constraints = [
            # nulls_distinct=False so the NULL-tenant (legacy/global) bucket
            # also enforces unique slugs/names.
            models.UniqueConstraint(
                fields=["tenant", "slug"], nulls_distinct=False,
                name="uniq_tag_tenant_slug",
            ),
            models.UniqueConstraint(
                fields=["tenant", "name"], nulls_distinct=False,
                name="uniq_tag_tenant_name",
            ),
        ]

    def clean(self):
        super().clean()
        from core.tags import tag_clash_message, tag_name_clash

        clash = tag_name_clash(self.name, tenant=self.tenant, exclude_pk=self.pk)
        if clash is not None:
            raise ValidationError({"name": tag_clash_message(clash)})

    @property
    def is_global(self) -> bool:
        """Deployment-global: no tenant, so every tenant sees it."""
        return self.tenant_id is None

    @property
    def text_color(self) -> str:
        """Black or white text for the badge - chosen by sRGB luminance.

        Returns '' for colorless tags (caller decides). Empty / malformed
        ``color`` is treated as colorless.
        """
        if not self.color:
            return ""
        h = self.color.lstrip("#")
        if len(h) != 6:
            return "#fff"
        try:
            r = int(h[0:2], 16)
            g = int(h[2:4], 16)
            b = int(h[4:6], 16)
        except ValueError:
            return "#fff"
        # Perceived luminance, sRGB approximation. Threshold biases slightly
        # toward white text since most palette colors are reasonably saturated.
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        return "#000" if luminance > 0.6 else "#fff"


class TaggedItem(GenericUUIDTaggedItemBase):
    """All Danbyte models use UUID PKs, so ``object_id`` must be a UUIDField
    (taggit's default ``GenericTaggedItemBase`` uses IntegerField and overflows
    on SQLite when the UUID is cast to int).
    """

    tag = models.ForeignKey(
        Tag,
        on_delete=models.CASCADE,
        related_name="tagged_items",
    )
    #: Set by a rule (``compliance.auto_tags``): ``{"since": iso time, "rules":
    #: [{"id", "name", "kind"}]}``. None = set by hand. Only the engine writes it.
    automatic = models.JSONField(null=True, blank=True, editable=False)


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SettingsRow(TimestampedModel):
    """A row of settings that several forms save, each its own part of it.

    A form reads the row, changes a few fields and saves. Written whole, it
    would put back what somebody else changed in between, silently. So a save
    writes the fields that are different from what was read, and takes the others
    as they are now."""

    #: Fields no save changes unless it names them (``update_fields``).
    ONLY_BY_NAME: tuple[str, ...] = ()

    class Meta:
        abstract = True

    @classmethod
    def from_db(cls, db, field_names, values):
        row = super().from_db(db, field_names, values)
        row._remember()
        return row

    def refresh_from_db(self, using=None, fields=None, **kwargs):
        super().refresh_from_db(using=using, fields=fields, **kwargs)
        self._remember(fields)

    def _remember(self, names=None) -> None:
        """What the row holds, all of it or only the fields in ``names``: a
        change to another field is still to be saved."""
        self._read = (self.__dict__.get("_read") or {} if names is not None else {}) | {
            f.attname: _as_read(self.__dict__[f.attname])
            for f in self._meta.concrete_fields if f.attname in self.__dict__
            and (names is None or f.name in names or f.attname in names)}

    def save(self, *args, **kwargs):
        read, names = self.__dict__.get("_read"), kwargs.get("update_fields")
        if names is not None and read is not None:
            super().save(*args, **kwargs)
            self._remember(names)
            return
        if args or read is None or self._state.adding or kwargs.get("force_insert"):
            super().save(*args, **kwargs)
        else:
            with transaction.atomic(using=kwargs.get("using") or self._state.db):
                now = type(self)._base_manager.select_for_update().filter(pk=self.pk).first()
                for name, was in read.items() if now is not None else ():
                    mine, theirs = getattr(self, name), getattr(now, name)
                    if (name in self.ONLY_BY_NAME or _as_read(mine) == was) \
                            and _as_read(mine) != _as_read(theirs):
                        setattr(self, name, _plain(theirs))
                super().save(**kwargs)
        self._remember()


def _plain(value):
    """The database hands out bytes as a view, which can't be copied."""
    return bytes(value) if isinstance(value, memoryview) else value


def _as_read(value):
    """A value to compare with later: a list or a dict changes in place, and a
    file is its name."""
    value = _plain(value)
    if isinstance(value, models.fields.files.FieldFile):
        return value.name
    return copy.deepcopy(value) if isinstance(value, (dict, list)) else value


class CustomFieldsMixin(models.Model):
    """Adds a JSONB ``custom_fields`` dict for user-defined attributes."""

    custom_fields = models.JSONField(
        default=dict,
        blank=True,
        help_text="User-defined custom fields",
    )

    class Meta:
        abstract = True


class TaggableMixin(models.Model):
    """Adds tags via the custom Tag/TaggedItem models (color-aware)."""

    tags = TaggableManager(blank=True, through=TaggedItem, manager=TagsManager)

    class Meta:
        abstract = True


class ScheduledRun(models.Model):
    """One execution of a periodic/background task - the run-log behind the Jobs
    page's "Scheduled tasks" section.

    Most of Danbyte's background work runs as systemd-timer oneshots that never
    touch RQ (the digest, discovery, drift dispatch, Outpost driver, cleanup,
    …). Each wraps its work in ``core.scheduled_runs.record_run`` so admins can
    see *that it ran, when, and how it went* - even for tasks that produce no
    other visible artifact. Append-only; old rows are pruned per task.
    """

    RUNNING = "running"
    OK = "ok"
    FAILED = "failed"
    SKIPPED = "skipped"
    STATUS_CHOICES = [
        (RUNNING, "Running"),
        (OK, "OK"),
        (FAILED, "Failed"),
        (SKIPPED, "Skipped"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.SlugField(max_length=64, help_text="Task key, e.g. 'digest'.")
    label = models.CharField(max_length=120, help_text="Human task name.")
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default=RUNNING)
    summary = models.CharField(max_length=500, blank=True, default="")
    detail = models.JSONField(default=dict, blank=True)
    started_at = models.DateTimeField(db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["name", "-started_at"])]

    def __str__(self) -> str:
        return f"{self.name} {self.status} @ {self.started_at:%Y-%m-%d %H:%M}"

    @property
    def duration_seconds(self) -> float | None:
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None


class Organization(TimestampedModel):
    """SaaS-level account (the Danbyte install owner). One per deployment for
    self-hosted installs; many for an MSP. Tenants live under an Organization.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255, unique=True)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ScheduledJob(TimestampedModel):
    """Whether a periodic job (``core.schedule``) is on. Only a job somebody has
    switched has a row; ``DANBYTE_SCHEDULER_OFF`` on the server wins over it. Asked
    through ``core.job_switch``."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.SlugField(max_length=64, unique=True)
    on = models.BooleanField(default=True, db_default=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                           blank=True, related_name="+")

    class Meta:
        verbose_name = "scheduled job"
        ordering = ["name"]

    def __str__(self) -> str:
        from .schedule import find

        task = find(self.name)
        return task.title if task else self.name


class SiteCertificate(TimestampedModel):
    """The certificate Danbyte itself is served on - one row (``pk=1``).

    The app never touches nginx and never holds root. It writes a pair into
    ``deploy/nginx/certs/`` (a folder it owns) and a stamp file; the root
    ``danbyte-tls.path`` unit the installer sets up notices the stamp, verifies
    the pair, keeps the old one aside, installs, tests and reloads nginx, and
    writes the outcome back for this row to show (``core.site_tls``).
    """

    class Source(models.TextChoices):
        NONE = "none", "Not managed here"
        UPLOAD = "upload", "Uploaded"
        SELF_SIGNED = "self-signed", "Self-signed"
        ACME = "acme", "ACME"

    source = models.CharField(max_length=16, choices=Source.choices, default=Source.NONE)
    #: Regenerate a self-signed certificate on the expiry beat once it has
    #: under thirty days left. Only meaningful for ``source=self-signed``.
    auto_renew = models.BooleanField(default=True)
    #: The names the last dropped certificate answered for (``DNS:x`` / ``IP:y``).
    names = models.JSONField(default=list, blank=True)
    #: For ``source=acme``: the request whose key and orders back the site.
    request = models.ForeignKey(
        "monitoring.CertificateRequest", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    issuer = models.ForeignKey(
        "monitoring.Issuer", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    dropped_sha256 = models.CharField(max_length=64, blank=True, default="")
    dropped_at = models.DateTimeField(null=True, blank=True)
    dropped_reason = models.CharField(max_length=200, blank=True, default="")
    updated_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "site certificate"

    def __str__(self) -> str:
        return f"Site certificate ({self.source})"

    @classmethod
    def load(cls) -> "SiteCertificate":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class DeploymentSettings(SettingsRow):
    """Deployment-wide notification + outbound-delivery settings (singleton).

    Self-hosted installs configure a single SMTP server and outbound-delivery
    options here, from the Admin → Email & Delivery page (``users.manage``
    only). These are infrastructure shared by the whole install - not
    tenant-scoped - so there is exactly one row (``pk=1``). The SMTP password
    lives in ``secrets`` (Fernet-encrypted), never returned in clear text.
    """

    #: Changed by a superuser with a proof (auth_api.prove_setting), and by no form
    #: that happens to save this row.
    ONLY_BY_NAME = ("prove_ask", "prove_minutes")

    SECURITY_CHOICES = [
        ("none", "None"),
        ("starttls", "STARTTLS"),
        ("ssl", "SSL/TLS"),
    ]

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)

    # ─── session security ────────────────────────────────────────────────
    # Idle timeout: sign a browser session out after this many minutes without a
    # request. Rolling - each request resets the window. 0 = no idle timeout
    # (Django's SESSION_COOKIE_AGE default applies). Enforced by
    # core.middleware.SessionIdleTimeoutMiddleware.
    session_idle_timeout_minutes = models.PositiveIntegerField(
        default=120,
        help_text="Log inactive users out after this many minutes. 0 = no idle "
                  "timeout. Default 120 (2 hours).",
    )

    # ─── background workers ──────────────────────────────────────────────
    # How many RQ worker processes the pool runs. Applied by writing a systemd
    # drop-in (RQ_WORKERS) and restarting danbyte-workers (Settings → Updates → Services,
    # superuser). Default mirrors the unit's baked-in RQ_WORKERS=8.
    rq_workers = models.PositiveSmallIntegerField(default=8)

    # ─── email / SMTP transport ──────────────────────────────────────────
    email_enabled = models.BooleanField(
        default=False,
        help_text="When off, email channels are skipped (other transports unaffected).",
    )
    smtp_host = models.CharField(max_length=255, blank=True, default="")
    smtp_port = models.PositiveIntegerField(default=587)
    smtp_security = models.CharField(
        max_length=8, choices=SECURITY_CHOICES, default="starttls"
    )
    smtp_username = models.CharField(max_length=255, blank=True, default="")
    # Fernet-encrypted {"password": "..."}.
    secrets = EncryptedJSONField(default=dict, blank=True)
    email_from = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text='From header, e.g. "Danbyte Alerts <alerts@acme.com>".',
    )

    # ─── outbound delivery (all transports) ──────────────────────────────
    public_base_url = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Public URL of this install, used to deep-link alerts in messages.",
    )
    webhook_timeout = models.PositiveSmallIntegerField(
        default=5, help_text="Seconds to wait for Slack/Teams/PagerDuty/webhook POSTs."
    )
    outbound_proxy = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Optional HTTP(S) proxy for outbound webhooks, e.g. http://proxy:3128.",
    )

    # ─── LDAP / Active Directory (optional, off by default) ──────────────
    LDAP_GROUP_TYPE_CHOICES = [
        ("ad", "Active Directory (nested)"),
        ("group_of_names", "groupOfNames (OpenLDAP)"),
        ("posix", "POSIX groups"),
    ]
    ldap_enabled = models.BooleanField(
        default=False,
        help_text="When on, users can authenticate against the directory below.",
    )
    ldap_server_uri = models.CharField(
        max_length=255, blank=True, default="",
        help_text="e.g. ldaps://dc01.acme.local or ldap://dc01.acme.local",
    )
    ldap_start_tls = models.BooleanField(
        default=False, help_text="Upgrade a plain ldap:// connection with StartTLS."
    )
    ldap_ignore_cert = models.BooleanField(
        default=False, help_text="Skip TLS certificate validation (lab use only)."
    )
    ldap_bind_dn = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Service account that may search the directory, e.g. "
                  "CN=danbyte,OU=Service,DC=acme,DC=local.",
    )
    # Bind password is Fernet-encrypted in `secrets["ldap_bind_password"]`.
    ldap_user_search_base = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Base DN to search for users, e.g. OU=Users,DC=acme,DC=local.",
    )
    ldap_user_search_filter = models.CharField(
        max_length=255, blank=True, default="(sAMAccountName=%(user)s)",
        help_text="%(user)s is replaced with the login name.",
    )
    ldap_attr_first_name = models.CharField(
        max_length=64, blank=True, default="givenName"
    )
    ldap_attr_last_name = models.CharField(max_length=64, blank=True, default="sn")
    ldap_attr_email = models.CharField(max_length=64, blank=True, default="mail")
    ldap_group_search_base = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Base DN to search for groups, e.g. OU=Groups,DC=acme,DC=local.",
    )
    ldap_group_type = models.CharField(
        max_length=16, choices=LDAP_GROUP_TYPE_CHOICES, default="ad"
    )
    ldap_require_group = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Optional group DN a user must belong to in order to sign in.",
    )

    # ─── general ─────────────────────────────────────────────────────────
    deployment_name = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text='Display name for this install - the app name shown in the '
        'sidebar header, the browser tab title, and the login page. '
        'Blank = "Danbyte".',
    )
    changelog_retention_days = models.PositiveSmallIntegerField(
        default=730,
        help_text="Days to keep change-log / audit entries before pruning. "
        "0 = keep forever.",
    )
    #: What the change log holds of syncs and polls (audit.bookkeeping).
    changelog_detail = models.CharField(
        max_length=12, default="changes", db_default="changes",
        choices=[("changes", "Changes"), ("everything", "Everything")],
        help_text="Changes: what people change, and what a sync changes on an object. "
        "Everything: each sync and poll as well.",
    )
    routine_log_retention_days = models.PositiveSmallIntegerField(
        default=30, db_default=30,
        help_text="Days to keep the entries of syncs and polls. 0 = keep forever.",
    )
    #: Entries about accounts, groups, permissions and tokens (audit.access).
    access_log_retention_days = models.PositiveSmallIntegerField(
        default=1825, db_default=1825,
        help_text="Days to keep change-log entries about who may do what. "
        "0 = keep forever. Never less than the other entries.",
    )
    # ── Housekeeping (core.housekeeping, run daily and after every upgrade) ──
    #: Before-upgrade database backups and code rollback archives kept each.
    upgrade_backups_keep = models.PositiveSmallIntegerField(
        default=3,
        db_default=3,
        help_text="Before-upgrade backups and code rollback archives to keep. "
        "Older ones are deleted after each upgrade and daily.",
    )
    #: Rotated log files (danbyte.log.1, gunicorn-access.log.2.gz, ...) older
    #: than this are deleted. The live files are logrotate's to size.
    log_retention_days = models.PositiveSmallIntegerField(
        default=30,
        db_default=30,
        help_text="Days to keep rotated log files in the log directory. "
        "0 = keep forever.",
    )
    favicon = models.ImageField(
        upload_to="branding/",
        null=True,
        blank=True,
        help_text="Custom browser-tab icon for this install. Blank = the "
        "default Danbyte icon. A small square PNG/ICO works best.",
    )
    login_logo = models.ImageField(
        upload_to="branding/",
        null=True,
        blank=True,
        help_text="Custom logo shown on the login page. Blank = the Danbyte "
        "logo. A wide transparent PNG works best.",
    )
    # De-emphasis, not lockout (#119): the login page hides the local form and
    # leads with the SSO buttons, but POST /api/auth/login/ keeps accepting
    # local and LDAP credentials, and a "sign in locally" link reveals the
    # form - the break-glass when the IdP is down.
    hide_local_login = models.BooleanField(
        default=False,
        help_text="Hide the username/password form on the login page when SSO "
        "providers exist. Local and LDAP sign-in stay reachable via a link.",
    )

    # ─── optional built-in device fields (admin-controlled visibility) ─────
    device_field_visibility = models.JSONField(
        default=dict,
        blank=True,
        help_text="Maps optional built-in device field keys → bool. Controls "
        "whether each optional field is shown on the device form/detail. "
        "Unset keys fall back to server-side defaults.",
    )

    # ─── faceplate component popover ──────────────────────────────────────
    component_popover_fields = models.JSONField(
        default=list,
        blank=True,
        help_text="Ordered field keys shown when hovering a port on a device "
        "faceplate. Empty = built-in defaults (name, type, state, VLAN, "
        "live, IPs).",
    )

    # ─── floor-plan tile popover ──────────────────────────────────────────
    floorplan_popover_fields = models.JSONField(
        default=list,
        blank=True,
        help_text="Ordered field keys shown in the floor-plan tile popover. "
        "Empty = the server-side default set.",
    )
    floorplan_popover_tile_overrides = models.JSONField(
        default=dict,
        blank=True,
        help_text="Per-tile-type popover field lists, keyed by tile-type slug. "
        "A slug that is ABSENT inherits floorplan_popover_fields - only store a "
        "list for types that genuinely differ.",
    )

    # ─── topology card lines ──────────────────────────────────────────────
    topology_card_fields = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text="Ordered field keys a topology Diagram card shows under the "
        "device name. Null = the built-in default; an empty list = name only.",
    )
    topology_card_role_overrides = models.JSONField(
        default=dict,
        db_default=models.Value({}, models.JSONField()),
        blank=True,
        help_text="Per-role card-line lists keyed role:<slug>. A role that is "
        "ABSENT inherits topology_card_fields; an empty list = name only.",
    )

    # ─── outbound-connection allowlist (SSRF guard exceptions) ────────────
    # CIDRs/hosts the SSRF guard permits despite resolving to private space -
    # e.g. an internal NetBox for the importer, or an internal SMTP relay.
    # DEPLOYMENT tier on purpose: a tenant admin must never be able to widen
    # the guard that exists to contain tenant admins. Merged with the
    # DANBYTE_SSRF_ALLOWLIST env var.
    ssrf_allowlist = models.JSONField(default=list, blank=True)

    # ─── secret store (for issuance keys: CSR / ACME private keys) ────────
    # Opt-in and DEPLOYMENT tier: it decides where the org's private keys live,
    # so a tenant admin must never set it. Blank = disabled (key-bearing
    # features fail closed). "local" keeps keys in an encrypted table; "vault"
    # keeps them in an external HashiCorp Vault / OpenBao. Vault connection
    # config (address, mount, auth) is added with the Vault backend; the token
    # lives in ``secrets`` (encrypted), never a plain column.
    # Validated against monitoring.secret_store's registry (plugins can add
    # kinds), so no fixed choices here.
    secrets_provider = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Where issuance private keys (CSR, ACME) are stored. Blank "
        "leaves those features disabled.",
    )
    # Vault/OpenBao connection (used only when secrets_provider == "vault").
    # The token is a secret and lives in ``secrets["vault_token"]``, never here.
    # Admin-configured + deployment-tier, so it may point at an internal/loopback
    # Vault - reached directly (TLS-verified), not via the tenant SSRF guard.
    vault_addr = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Vault/OpenBao base URL, e.g. https://vault.example.lan:8200.",
    )
    vault_mount = models.CharField(
        max_length=64, blank=True, default="danbyte",
        help_text="KV v2 mount path secrets are written under.",
    )
    vault_verify_tls = models.BooleanField(default=True)
    # An http:// address sends the token and every secret unencrypted, so it
    # takes this explicit opt-in (#569).
    vault_allow_http = models.BooleanField(
        default=False, db_default=False,
        help_text="Allow a plain http:// Vault address.",
    )

    # Azure Key Vault connection (used only when secrets_provider == "azure").
    # The client secret is a secret and lives in ``secrets["azure_client_secret"]``,
    # never here. Deployment-tier for the same reason as vault_addr, which is
    # also what lets it name a sovereign-cloud or Azure Stack endpoint.
    azure_vault_url = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Key Vault URL, e.g. https://kv-danbyte.vault.azure.net.",
    )
    azure_directory_id = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Entra ID directory (tenant) ID the app registration lives in.",
    )
    azure_client_id = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Application (client) ID of the app registration.",
    )
    azure_authority = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Sign-in endpoint. Blank uses login.microsoftonline.com; set "
        "it for Azure Government or another sovereign cloud.",
    )

    # ─── the in-app assistant's model connection ─────────────────────────
    # Deployment tier on purpose: a tenant admin must not choose where the
    # conversation is sent or where the key lives. The key itself is in
    # ``secrets["ai_api_key"]``. The "local" provider is reached directly
    # (it is RFC1918 by definition), same rationale as vault_addr above.
    ai_provider = models.CharField(
        max_length=16, blank=True, default="",
        help_text="anthropic, openai (any OpenAI-compatible API), azure or local. "
        "Blank leaves the in-app assistant unconfigured.",
    )
    ai_model = models.CharField(max_length=120, blank=True, default="")
    ai_base_url = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Blank uses the provider's own endpoint; set it for a "
        "gateway or a local model server.",
    )
    ai_verify_tls = models.BooleanField(default=True)
    # Only for "azure": ``ai_model`` is the name of the deployment, and the
    # client secret is in ``secrets["ai_client_secret"]``. Its own application,
    # not Key Vault's: one for both would let the chat's credential read the
    # stored secrets.
    AI_AUTH_CHOICES = [("entra", "Entra ID"), ("key", "API key")]
    ai_auth = models.CharField(
        max_length=8, choices=AI_AUTH_CHOICES, default="entra", db_default="entra",
        help_text="How Danbyte signs in to Azure OpenAI.",
    )
    ai_directory_id = models.CharField(
        max_length=64, blank=True, default="", db_default="",
        help_text="Entra ID directory (tenant) ID the app registration lives in.",
    )
    ai_client_id = models.CharField(
        max_length=64, blank=True, default="", db_default="",
        help_text="Application (client) ID of the app registration.",
    )
    ai_authority = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        help_text="Sign-in endpoint. Blank uses login.microsoftonline.com.",
    )

    # ─── site map tiles ──────────────────────────────────────────────────
    # Blank = OpenStreetMap's donated tile servers (light use only, per
    # https://operations.osmfoundation.org/policies/tiles/ - which also asks
    # apps NOT to hard-code the URL, hence this setting). Heavy or offline
    # deployments point this at their own raster tile server.
    map_tile_url = models.URLField(
        blank=True, default="",
        help_text="Raster tile URL template with {z}/{x}/{y} placeholders. "
        "Blank = OpenStreetMap's standard tiles.",
    )
    map_tile_attribution = models.CharField(
        max_length=512, blank=True, default="",
        help_text="Attribution HTML shown on the map (required by most tile "
        "providers). Blank = the OpenStreetMap attribution.",
    )
    # Satellite basemap (the map's "Satellite" toggle). Blank = Esri World
    # Imagery, which permits free use with attribution.
    map_satellite_url = models.URLField(
        blank=True, default="",
        help_text="Satellite tile URL template ({z}/{x}/{y} or {z}/{y}/{x}). "
        "Blank = Esri World Imagery.",
    )
    map_satellite_attribution = models.CharField(
        max_length=512, blank=True, default="",
    )
    # Street basemap kind (#467). Raster = the tile URL above, labels baked
    # into the images. Vector = tiles the browser draws with the style that
    # ships with Danbyte, so it can pick the label language. The column
    # default is raster, so an upgraded install keeps what it had; load()
    # gives a brand-new install vector.
    MAP_BASEMAP_CHOICES = [("raster", "Raster tiles"), ("vector", "Vector tiles")]
    map_basemap = models.CharField(
        max_length=8, choices=MAP_BASEMAP_CHOICES, default="raster", db_default="raster",
    )
    map_vector_url = models.URLField(
        blank=True, default="", db_default="",
        help_text="TileJSON (Shortbread schema) or MapLibre style URL. Blank = "
        "the OpenStreetMap Foundation's Shortbread vector tiles.",
    )
    map_vector_attribution = models.CharField(
        max_length=512, blank=True, default="", db_default="",
        help_text="Attribution HTML for the vector tiles. Blank = the "
        "OpenStreetMap attribution.",
    )
    MAP_LABEL_CHOICES = [
        ("en", "English"),
        ("en_local", "English and local"),
        ("browser", "Browser language"),
        ("browser_local", "Browser language and local"),
        ("local", "Local"),
    ]
    map_label_language = models.CharField(
        max_length=16, choices=MAP_LABEL_CHOICES, default="en", db_default="en",
        help_text="Default label language of the vector basemap; each user "
        "can override it in their preferences.",
    )

    # ─── the look of a user who picked none (auth_api.user_prefs) ────────
    default_theme = models.CharField(
        max_length=8, default="system", db_default="system",
        choices=[("system", "System"), ("light", "Light"), ("dark", "Dark")])
    default_menu_style = models.CharField(
        max_length=8, default="standard", db_default="standard",
        choices=[("standard", "Standard"), ("side", "Side panel")])
    default_menu_spacing = models.CharField(
        max_length=12, default="comfortable", db_default="comfortable",
        choices=[("comfortable", "Normal"), ("compact", "Compact")])

    # ─── site separation (opt-in, off by default) ────────────────────────
    # Its own override group on TenantSettings (like the floor-plan popover):
    # flipping separation must not force a tenant to fork its sharing policy.
    enhanced_site_separation = models.BooleanField(
        default=False,
        help_text="When on, each site behaves like a mini-tenant for "
        "site-scoped users: pickers only offer their sites, new objects "
        "default there, and catalog entries they create are local to their "
        "site. Cross-site users and admins are unaffected.",
    )
    allow_site_settings = models.BooleanField(
        default=False,
        help_text="When on, site admins (site editors, or holders of a "
        "sitesettings grant) may manage their own site's settings - e.g. "
        "email delivery.",
    )
    PEOPLE_VISIBILITY_CHOICES = [
        ("tenant", "Everyone in the tenant"),
        ("site", "Only people who share a site"),
    ]
    people_visibility = models.CharField(
        max_length=8, choices=PEOPLE_VISIBILITY_CHOICES, default="tenant", db_default="tenant",
        help_text="Whose names people see. With `site`, a person whose access "
        "is limited to sites sees the names of the people at those sites, of "
        "those with access to the whole tenant and of those they work with.",
    )
    people_pages = models.BooleanField(
        default=True, db_default=True,
        help_text="Whether a person's name leads to their page for everybody "
        "who sees the name. Off: for administrators only.",
    )
    # Superuser only; off clears what is stored (auth_api.last_seen).
    show_last_seen = models.BooleanField(
        default=True, db_default=True,
        help_text="Keep and show when each person last used Danbyte: one time "
        "per person, overwritten. Off: not stored either.",
    )

    # ─── sharing & delegation (opt-in, off by default) ───────────────────
    allow_site_editor_delegation = models.BooleanField(
        default=False,
        help_text="When on, a site editor (local IT) may invite their own "
        "viewers to the site(s) they edit - without a global admin.",
    )

    # ─── scheduled config-drift dispatch (opt-in, off by default) ─────────
    config_drift_enabled = models.BooleanField(
        default=False,
        help_text="When on, Danbyte periodically dispatches a config-drift run "
        "to every enabled automation target.",
    )
    config_drift_interval_minutes = models.PositiveIntegerField(
        default=60,
        help_text="Minimum minutes between scheduled config-drift dispatches.",
    )
    config_drift_last_run = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp of the last scheduled config-drift dispatch.",
    )

    # ─── in-browser SSH terminal (opt-in, off by default) ─────────────────
    # A deployment-admin decision: bridging a browser to a device shell is a
    # high-trust capability, so it stays fail-closed until explicitly enabled.
    # Even when on, each session still re-checks the device `connect` verb,
    # device view scope, tenant, host-key identity, and audits open/close.
    ssh_terminal_enabled = models.BooleanField(
        default=False,
        help_text="Allow the in-browser SSH terminal. Off by default: enabling "
        "it lets holders of the device 'connect' verb open a shell to a device "
        "through Danbyte. Sessions verify the host key and are audited.",
    )
    # Every open session follows a change of these (monitoring.ssh_sessions).
    ssh_terminal_per_person = models.PositiveIntegerField(
        default=5, db_default=5, validators=[MinValueValidator(1), MaxValueValidator(50)],
        help_text="Open sessions one person may have.")
    ssh_terminal_total = models.PositiveIntegerField(
        default=50, db_default=50, validators=[MinValueValidator(1), MaxValueValidator(1000)],
        help_text="Open sessions on this Danbyte.")
    ssh_terminal_idle_minutes = models.PositiveIntegerField(
        default=30, db_default=30, validators=[MinValueValidator(1), MaxValueValidator(1440)],
        help_text="End a session after this many minutes without input.")
    ssh_terminal_max_minutes = models.PositiveIntegerField(
        default=480, db_default=480, validators=[MinValueValidator(1), MaxValueValidator(10080)],
        help_text="The longest a session lasts, in minutes.")
    ssh_terminal_keep_minutes = models.PositiveIntegerField(
        default=2, db_default=2, validators=[MaxValueValidator(10)],
        help_text="Keep a session this many minutes for its page to come back. 0 = end it.")

    @property
    def terminal_on(self) -> bool:
        """Whether the terminal may be used: the setting, unless
        ``DANBYTE_TERMINAL_ALLOWED`` forbids it. Ask this, not the field."""
        from django.conf import settings

        return bool(settings.TERMINAL_ALLOWED and self.ssh_terminal_enabled)

    # ─── API tokens and stored secrets (auth_api.prove) ────────────────────
    tokens_may_read_secrets = models.BooleanField(
        default=True, db_default=True,
        help_text="An API token may be allowed to read stored secrets, by somebody who "
        "may reveal them. Off: none can, whatever it is set to.",
    )

    # ─── personal logins (monitoring.personal_logins) ─────────────────────
    PERSONAL_LOGIN_CHOICES = [
        ("on", "Passwords and SSH keys"),
        ("keys", "SSH keys only"),
        ("off", "Off"),
    ]
    personal_logins = models.CharField(
        max_length=8, choices=PERSONAL_LOGIN_CHOICES, default="on", db_default="on",
        help_text="Whether people may keep logins of their own for the SSH terminal.",
    )
    personal_login_max_age_days = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="A personal login has to be typed again after this many days. "
        "Empty: never.",
    )
    personal_login_show_own = models.BooleanField(
        default=False, db_default=False,
        help_text="A person may read their own saved password again, after proving "
        "it's them. Off: it can only be replaced.",
    )

    # ─── Prove it's you (auth_api.prove) ──────────────────────────────────
    # Changed by a superuser in the browser only (auth_api.prove_setting) or on
    # the server; deliberately in no general settings form.
    PROVE_ASK_CHOICES = [
        ("always", "Always"),
        ("secrets", "Only for secrets"),
        ("off", "Off"),
    ]
    prove_ask = models.CharField(
        max_length=8, choices=PROVE_ASK_CHOICES, default="always", db_default="always",
        help_text="When a signed-in person has to prove it's them before a stored secret "
        "is shown, sent somewhere new, or used.",
    )
    prove_minutes = models.PositiveSmallIntegerField(
        default=5, db_default=5,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text="How long one proof counts, in minutes.",
    )

    # ─── built-in discovery (#451) ─────────────────────────────────────────
    # The deployment switch while DANBYTE_DISCOVERY_ENABLED is unset; the
    # environment wins when it is set (discovery.gate). Off by default; each
    # tenant still turns its own Discovery integration on.
    discovery_enabled = models.BooleanField(
        default=False, db_default=False,
        help_text="Allow built-in discovery on this deployment (unless "
        "DANBYTE_DISCOVERY_ENABLED decides).",
    )

    # ─── scheduled email digest (opt-in, off by default) ──────────────────
    # Deployment-wide DEFAULTS; a tenant can override the whole group via
    # TenantSettings.override_digest. Per-tenant send bookkeeping
    # (digest_last_run) lives on TenantSettings.
    DIGEST_FREQUENCY_CHOICES = [("daily", "Daily"), ("weekly", "Weekly")]
    digest_enabled = models.BooleanField(
        default=False,
        help_text="Email a periodic monitoring/status digest to the recipients "
        "below.",
    )
    digest_frequency = models.CharField(
        max_length=8, choices=DIGEST_FREQUENCY_CHOICES, default="weekly",
    )
    digest_weekday = models.PositiveSmallIntegerField(
        default=0,
        help_text="Day to send the weekly digest (0=Monday … 6=Sunday).",
    )
    digest_recipients = models.TextField(
        blank=True, default="",
        help_text="Digest recipients - comma/newline-separated email addresses.",
    )
    # Separate, certificate-focused digest - expiry/renewal summary - fired
    # independently of the monitoring digest (own enable flag + own recipients,
    # falling back to the digest recipients when blank). Same cadence/override
    # group as the monitoring digest.
    cert_digest_enabled = models.BooleanField(
        default=False,
        help_text="Email a periodic certificate-expiry digest, separate from the "
        "monitoring digest.",
    )
    cert_digest_recipients = models.TextField(
        blank=True, default="",
        help_text="Certificate-digest recipients. Blank uses the digest "
        "recipients above.",
    )

    # ─── date & time display ──────────────────────────────────────────────
    # Deployment-wide defaults for how the UI renders dates and times. A
    # tenant may override the group (TenantSettings.override_datetime); a
    # user may override the tenant via the "auto"-valued prefs keys in
    # auth_api.user_prefs. Resolution: user → tenant → deployment.
    DATE_FORMAT_CHOICES = [
        ("YYYY-MM-DD", "2026-01-31 (ISO)"),
        ("DD.MM.YYYY", "31.01.2026"),
        ("DD/MM/YYYY", "31/01/2026"),
        ("MM/DD/YYYY", "01/31/2026"),
        ("DD MMM YYYY", "31 Jan 2026"),
    ]
    TIME_STYLE_CHOICES = [
        ("24h", "24-hour (14:30)"),
        ("12h", "12-hour (2:30 PM)"),
    ]
    date_format = models.CharField(
        max_length=16,
        choices=DATE_FORMAT_CHOICES,
        default="YYYY-MM-DD",
        help_text="How the UI renders calendar dates by default.",
    )
    time_style = models.CharField(
        max_length=4,
        choices=TIME_STYLE_CHOICES,
        default="24h",
        help_text="24-hour or 12-hour AM/PM clock for rendered times.",
    )
    display_timezone = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="IANA timezone (e.g. Europe/Copenhagen) for what no one "
        "person reads (reports, digests, channel mails) and, with "
        "one_timezone, for every page. Blank = the server's TIME_ZONE.",
    )
    one_timezone = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Everybody sees times in display_timezone. Off: each person "
        "sees them in the zone of their own computer.",
    )

    # ─── human-readable object numbers (numid) ───────────────────────────
    human_ids_enabled = models.BooleanField(
        default=True,
        help_text="When on, objects expose a short per-tenant sequential number "
        "(numid) alongside their UUID - e.g. so a cable physically tagged '27' "
        "maps to cable #27. Numbers are namespaced per tenant, so each tenant "
        "counts from 1 independently.",
    )
    # Faceplates and photo panels draw a port that is only "marked connected"
    # (a cable in it nobody documented) lit like a cabled one.
    faceplate_mark_connected_lit = models.BooleanField(
        default=False,
        help_text="Faceplates and photo ports light up ports marked connected "
                  "like cabled ones.",
    )
    # The derived interface prefix ("Ethernet1/") in front of each port group
    # on a rendered faceplate. Off by default: on dense switches it pushes the
    # panel past its card and every device spawns with a scrollbar.
    faceplate_group_labels = models.BooleanField(
        default=False,
        help_text="Rendered faceplates print each port group's interface prefix "
                  "(Ethernet1/) in front of its cages.",
    )
    # Text printed inside each port's cage or photo marker, on the drawn
    # faceplate, the photo panel and the 3D room alike: the port's own label
    # ("A01"), the cable's label, or what sits at the far end. The text is
    # fitted to the marker and never leaves it; five characters or fewer
    # stay readable. A device can force it on or off (Device.port_labels)
    # and a port can opt out (Interface.hide_label).
    PORT_LABEL_SOURCES = [
        ("", "Off"),
        ("interface", "Port label"),
        ("cable", "Cable label"),
        ("peer_device", "Far-end device"),
        ("peer_port", "Far-end port label"),
    ]
    faceplate_port_labels = models.CharField(
        max_length=16, choices=PORT_LABEL_SOURCES, blank=True, default="", db_default="",
        help_text="What faceplates, photo panels and the 3D room print inside "
                  "each port marker; blank prints nothing.",
    )
    faceplate_port_label_color = models.CharField(
        max_length=7, blank=True, default="#ffffff", db_default="#ffffff",
        help_text="Text colour of the port labels (#rrggbb).",
    )
    # Port utilization counts physical interfaces and front ports. On, it
    # counts virtual interfaces (SVIs, LAGs, loopbacks, tunnels) too - the
    # device and stack cards, the Port utilization page, the Devices list,
    # spec sheets and port-utilization alerts alike. Read it through
    # core.effective_settings.port_count_virtual, never directly.
    port_count_virtual = models.BooleanField(
        default=False, db_default=False,
        help_text="Port utilization counts virtual interfaces (SVIs, LAGs, "
                  "loopbacks, tunnels) as ports.",
    )

    # ─── in-app updates ──────────────────────────────────────────────────
    # Release repo Danbyte checks for updates. Blank = the official repo. The
    # token (private repos) lives in ``secrets["release_repo_token"]``.
    release_repo_url = models.CharField(max_length=512, blank=True, default="")
    # Airgapped installs: skip every outbound update-check (the version fetch
    # from the release repo) and disable auto-update. Bundles are still uploaded
    # and applied manually. When on, upgrade.py / auto_upgrade.py short-circuit
    # before any network call.
    disable_update_check = models.BooleanField(default=False)
    # Hide the "update available" badge in the top bar without disabling the
    # check itself (admins still see updates on the Updates page).
    hide_update_badge = models.BooleanField(default=False)
    auto_update_enabled = models.BooleanField(default=False)
    update_channel = models.CharField(
        max_length=8,
        choices=[("stable", "Stable only"), ("any", "Any (incl. prerelease)")],
        default="stable",
    )
    # Optional maintenance window for auto-update (local time); blank = anytime.
    update_window_days = models.CharField(max_length=32, blank=True, default="")
    update_window_start = models.CharField(max_length=5, blank=True, default="")
    update_window_end = models.CharField(max_length=5, blank=True, default="")
    # Ids of the post-upgrade steps (core/upgrade_notes.py) an admin marked
    # done. A fresh install starts with everything up to its version.
    upgrade_notes_done = models.JSONField(default=list, blank=True)
    # When each release first ran here: {"0.21.0": "<ISO time>"}, keyed by
    # release (a 0.21.0-devN build counts as 0.21.0). Written once per
    # release after migrate (core.whats_new.record_first_run); a user who
    # joined after a release first ran never sees its highlights.
    version_first_seen = models.JSONField(default=dict, blank=True, db_default={})
    # "Show what's new after updates": off, the highlights dialog never opens
    # by itself for anyone; the user menu still opens it.
    whats_new_enabled = models.BooleanField(default=True, db_default=True)

    # ─── first-time setup (core/setup.py) ────────────────────────────────
    # When a deployment admin completed or skipped the setup wizard. Null on
    # a fresh install, which is what opens the wizard; the migration that
    # added it marks every install that already had data as complete.
    setup_completed_at = models.DateTimeField(null=True, blank=True)

    # Set while the administrators know that the scheduler has stopped: when it
    # last ran (core/scheduler_watch.py).
    scheduler_down_since = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "deployment settings"
        verbose_name_plural = "deployment settings"

    def __str__(self) -> str:
        return "Deployment settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls) -> "DeploymentSettings":
        obj = cls.objects.filter(pk=1).first()
        if obj is None:
            # First run: nothing to do "after upgrading" to the version we
            # were installed at. An upgraded install keeps [] from the
            # migration, so its notes stay pending. Created with it in one
            # write, not created and then updated.
            # Same rule for the basemap (#467): a new install starts on vector
            # tiles; an upgraded one has its row and keeps raster.
            # The release it starts on first ran now, so nobody joining
            # later is shown highlights from before the install.
            from django.utils import timezone

            from .upgrade_notes import ids_up_to
            from .version import release_core, system_version

            version = system_version()["version"]
            obj, _ = cls.objects.get_or_create(
                pk=1,
                defaults={
                    "upgrade_notes_done": ids_up_to(version),
                    "map_basemap": "vector",
                    "version_first_seen": {
                        release_core(version): timezone.now().isoformat(),
                    },
                },
            )
        return obj


class Dashboard(TimestampedModel):
    """A named dashboard: a widget layout with a scope and a time frame.

    The home dashboard (``/``) stays each user's own layout; these are the
    extra boards - "Aarhus DC", "Core SLA", the NOC wall. Private by default;
    ``visibility`` shares it with the tenant or with named groups. Only the
    owner edits it, and every widget loads its data with the *viewer's*
    permissions, so a shared board never shows more than its viewer could
    see anyway.

    ``scope`` narrows every widget that reads the dashboard payload or the
    monitoring figures: ``{"site": [ids], "region": [...], "role": [...],
    "device_type": [...], "tag": [slugs], "sla": [agreement ids]}``.
    """

    from django.conf import settings as _settings

    VISIBILITY = [("private", "Only me"), ("tenant", "Everyone in the tenant"),
                  ("groups", "Chosen groups")]
    FRAMES = [("24h", "24 hours"), ("7d", "7 days"), ("30d", "30 days"),
              ("90d", "90 days")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="dashboards"
    )
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True, default="")
    owner = models.ForeignKey(
        _settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="dashboards"
    )
    visibility = models.CharField(max_length=8, choices=VISIBILITY, default="private")
    groups = models.ManyToManyField("auth.Group", blank=True, related_name="dashboards")
    #: The same {v: 2, items: [...]} layout the home dashboard stores.
    layout = models.JSONField(default=dict, blank=True)
    scope = models.JSONField(default=dict, blank=True)
    frame = models.CharField(max_length=4, choices=FRAMES, default="7d")
    #: Seconds between refreshes; 0 = only when opened.
    refresh_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["tenant", "owner"])]

    def __str__(self) -> str:
        return self.name


class SavedFilter(TimestampedModel):
    """A named set of list-page filters - "my racks in Aarhus", "decommissioning
    switches" - so a view an operator rebuilds every morning is one click.

    The filters are stored as the list page's own state (``query``), not as a
    query string or an ORM lookup: every list derives its rail from the columns
    it renders, so the same shape works for devices, prefixes, VLANs and the
    rest without a per-model filter grammar. A saved filter therefore describes
    *the page*, and ``object_type`` says which one.

    Scoping: tenant-scoped like everything else, and **private by default** -
    ``shared`` publishes it to everyone in the tenant. Only the person who wrote
    a filter (or someone with change rights on saved filters) can edit it, so a
    shared view can't be redefined under its users.
    """

    from django.conf import settings as _settings

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="saved_filters"
    )
    #: RBAC object slug of the list this belongs to, e.g. "device".
    object_type = models.SlugField(max_length=64)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True, default="")
    #: The list page's filter state: ``{"q": "...", "facets": {...}}``.
    query = models.JSONField(default=dict, blank=True)
    shared = models.BooleanField(
        default=False,
        help_text="Visible to everyone in this tenant, not just you.",
    )
    created_by = models.ForeignKey(
        _settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="saved_filters",
    )

    class Meta:
        ordering = ["object_type", "name"]
        indexes = [models.Index(fields=["tenant", "object_type"])]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "object_type", "created_by", "name"],
                name="uniq_saved_filter_name_per_owner",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SavedFilterDefault(TimestampedModel):
    """The saved view a list opens with (#523): one per list, per person
    (``user`` set) or for the whole tenant (``user`` empty - everyone without
    a default of their own). A personal default is a preference like the
    filter itself; the tenant's is change-logged.

    The view must be one its readers can open: your own or a shared one for
    yourself, a shared one for the tenant. Unsharing a view drops the defaults
    other people had on it (``core.saved_filters``)."""

    from django.conf import settings as _settings

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="saved_filter_defaults"
    )
    object_type = models.SlugField(max_length=64)
    #: Empty: the tenant's default.
    user = models.ForeignKey(
        _settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="saved_filter_defaults",
    )
    saved_filter = models.ForeignKey(
        SavedFilter, on_delete=models.CASCADE, related_name="defaults"
    )

    class Meta:
        ordering = ["object_type"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "object_type", "user"],
                name="uniq_saved_filter_default",
                nulls_distinct=False,
            ),
        ]

    def __str__(self) -> str:
        whose = self.user.get_username() if self.user_id else "tenant"
        return f"{self.object_type} default ({whose})"


class BookmarkFolder(TimestampedModel):
    """A per-user folder for saved page links. Folders are self-nesting so the
    sidebar can present a compact favourites tree without tenant coupling."""

    from django.conf import settings as _settings

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        _settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bookmark_folders",
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="children",
    )
    name = models.CharField(max_length=120)
    weight = models.IntegerField(default=0)

    class Meta:
        ordering = ["weight", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "parent", "name"],
                name="uniq_user_bookmark_folder_name",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Bookmark(TimestampedModel):
    """A per-user saved page link, surfaced on the dashboard. Stores the SPA
    path (with query string) so a filtered view can be saved verbatim. A page
    that every tenant has follows the person; one device or a filtered list
    stays in its tenant (``core.bookmarks.for_every_tenant``)."""

    from django.conf import settings as _settings

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        _settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bookmarks",
    )
    folder = models.ForeignKey(
        BookmarkFolder,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="bookmarks",
    )
    #: The tenant it belongs to. None: shown in all of them.
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    label = models.CharField(max_length=120)
    url = models.CharField(max_length=500, help_text="SPA path, e.g. /prefixes?status=active")
    weight = models.IntegerField(default=0)

    class Meta:
        ordering = ["folder__weight", "folder__name", "weight", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "tenant", "url"], name="uniq_user_tenant_bookmark_url",
                nulls_distinct=False)
        ]

    def __str__(self) -> str:
        return f"{self.label} ({self.url})"


class TenantGroup(TimestampedModel):
    """A self-nesting grouping of tenants (region → business unit → customer),
    org-scoped like the tenants it organises. Matches NetBox's tenantgroup so
    tenant hierarchies import losslessly. Zero pre-filled data."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="tenant_groups"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="children",
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        unique_together = [("org", "slug")]

    def clean(self):
        # Cycle guard - a group can't be its own ancestor.
        seen, node = {self.pk}, self.parent
        while node is not None:
            if node.pk in seen:
                from django.core.exceptions import ValidationError

                raise ValidationError({"parent": "This would create a cycle."})
            seen.add(node.pk)
            node = node.parent

    def __str__(self) -> str:
        return self.name


def tenant_picture_to(instance, filename) -> str:
    """A random name, which says nothing of the tenant."""
    return f"tenant-pictures/{uuid.uuid4().hex}.webp"


class Tenant(TimestampedModel):
    """Hard isolation scope inside an organization.

    For an MSP, one tenant per customer. For a single-company deployment,
    one tenant. Tenants are never displayed together - the UI shows the
    currently-selected tenant only.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="tenants"
    )
    group = models.ForeignKey(
        TenantGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="tenants",
        help_text="Optional grouping in the org's tenant-group tree.",
    )
    name = models.CharField(max_length=255)
    slug = models.SlugField()
    color = models.CharField(
        max_length=7,
        blank=True,
        default="",
        validators=[validate_hex_color],
        help_text="Optional 7-char hex. Used as a small indicator dot in the topbar.",
    )
    #: Fitted into a square on upload (core.pictures). Blank = the first letter.
    picture = models.FileField(
        upload_to=tenant_picture_to, max_length=255, blank=True, default="", db_default="",
    )
    #: ``light`` or ``dark``: the tile its picture reads on.
    picture_ground = models.CharField(max_length=8, blank=True, default="", db_default="")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    #: Set while a background run deletes it (``core.tenant_lock``), with what
    #: ``is_active`` was before: it is off meanwhile.
    deleting_at = models.DateTimeField(null=True, blank=True, editable=False)
    deleting_was_active = models.BooleanField(null=True, blank=True, editable=False)
    prefs = models.JSONField(
        default=dict, blank=True,
        help_text=("Tenant-wide admin-set defaults: page size override, "
                   "default IP status / role, gateway role, etc. Users can "
                   "still override on their own UserProfile.prefs."),
    )

    class Meta:
        ordering = ["name"]
        unique_together = [("org", "slug"), ("org", "name")]

    def __str__(self) -> str:
        return self.name


#: What a token, a script or an assistant may write (auth_api.write_modes).
WRITE_MODES = [("full", "Write live"), ("propose", "Propose only"), ("read", "Read only")]


class TenantSettings(SettingsRow):
    """Per-tenant overrides of selected :class:`DeploymentSettings` groups.

    Each group carries an ``override_*`` toggle - off (the default, and the
    absence of a row) means the tenant inherits the deployment-wide value; on
    means this row's fields win. Field names deliberately **mirror**
    ``DeploymentSettings`` so the consumers (``build_email_connection``, the
    LDAP backend builder, the sharing gates) work unchanged with either object.
    Resolution lives in :mod:`core.effective_settings`. Secrets (SMTP password,
    LDAP bind password) are Fernet-encrypted in ``secrets``, never serialized.
    See ``docs/architecture/tenant-settings.md``.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, related_name="settings"
    )

    # ─── per-group override toggles (off = inherit deployment default) ────
    override_email = models.BooleanField(default=False)
    override_ldap = models.BooleanField(default=False)
    override_human_ids = models.BooleanField(db_default=False, default=False)
    override_device_fields = models.BooleanField(default=False, db_default=False)
    override_sharing = models.BooleanField(default=False)

    # Default dashboard widget layout for NEW users of this tenant (a list of
    # widget ids). Empty = fall back to the built-in default. Admins set it;
    # every user reads it via the dashboard payload as their starting layout.
    default_dashboard_widgets = models.JSONField(default=list, blank=True)

    # ─── email / SMTP (mirrors DeploymentSettings) ─────────────────────────
    email_enabled = models.BooleanField(default=False)
    smtp_host = models.CharField(max_length=255, blank=True, default="")
    smtp_port = models.PositiveIntegerField(default=587)
    smtp_security = models.CharField(
        max_length=8, choices=DeploymentSettings.SECURITY_CHOICES, default="starttls"
    )
    smtp_username = models.CharField(max_length=255, blank=True, default="")
    email_from = models.CharField(max_length=255, blank=True, default="")

    # ─── device fields, object numbers (mirror DeploymentSettings) ─────────
    device_field_visibility = models.JSONField(default=dict, blank=True)
    human_ids_enabled = models.BooleanField(default=True)

    # ─── floor-plan popover (its OWN override group) ───────────────────────
    # Each group has a switch of its own, so a tenant that changes one does not
    # stop following the others.
    override_floorplan_popover = models.BooleanField(default=False)
    floorplan_popover_fields = models.JSONField(default=list, blank=True)
    floorplan_popover_tile_overrides = models.JSONField(default=dict, blank=True)

    # ─── topology card lines (its OWN override group) ──────────────────────
    # Same reasoning as the popover group. Null fields = the built-in default.
    override_topology_card = models.BooleanField(default=False, db_default=False)
    topology_card_fields = models.JSONField(null=True, blank=True, default=None)
    topology_card_role_overrides = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField())
    )

    # The saved view a bare /topology opens for everyone in the tenant; null =
    # No view. Not an override group: there is no deployment-wide view to
    # inherit. A pointer here rather than a flag on the view, so setting it
    # never bumps the view's updated_at (its stale-save check); deleting the
    # view clears it. Written through /api/topology-views/default/.
    default_topology_view = models.ForeignKey(
        "api.TopologyView",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    # ─── site separation (its OWN override group, mirrors DeploymentSettings)
    # Same reasoning as the popover group: a tenant flipping separation must
    # not be forced to fork the whole sharing group to do it.
    override_separation = models.BooleanField(default=False)
    enhanced_site_separation = models.BooleanField(default=False)
    allow_site_settings = models.BooleanField(default=False)
    people_visibility = models.CharField(
        max_length=8, choices=DeploymentSettings.PEOPLE_VISIBILITY_CHOICES,
        default="tenant", db_default="tenant",
    )
    people_pages = models.BooleanField(default=True, db_default=True)

    # ─── sharing & delegation (mirrors DeploymentSettings) ─────────────────
    allow_site_editor_delegation = models.BooleanField(default=False)
    # Any site may send equipment to any other site of the tenant without
    # rights there (docs/features/deliveries.md); off leaves sending to
    # people who may change devices at both ends. Tenant-only, no mirror.
    sites_may_send = models.BooleanField(default=True, db_default=True)
    # The on-call badge in the top bar (#245), and whether it goes away while
    # nobody is on call. Without a team there is no badge. Tenant-only, no mirror.
    oncall_badge = models.BooleanField(default=True, db_default=True)
    oncall_badge_hide_empty = models.BooleanField(default=False, db_default=False)
    # Whether change sets need approval at all. The rules say which and by whom
    # (planning.ApprovalRule); this follows them, and on without any rule it
    # asks for one technical approval on every set, as it did before the rules.
    change_sets_need_approval = models.BooleanField(default=False, db_default=False)
    # What a set must say before it is submitted for a business approval
    # (planning.approval_rules.FIELDS); null is the default choice.
    change_set_fields = models.JSONField(null=True, blank=True)
    # The most an API token, a script and an assistant may do here
    # (auth_api.write_modes): it wins over what each one is set to.
    max_token_mode = models.CharField(
        max_length=8, choices=WRITE_MODES, default="full", db_default="full")
    max_script_mode = models.CharField(
        max_length=8, choices=WRITE_MODES, default="full", db_default="full")
    max_agent_mode = models.CharField(
        max_length=8, choices=WRITE_MODES, default="full", db_default="full")

    # ─── date & time display (its OWN override group, mirrors Deployment) ──
    # Same reasoning as separation/popover: changing the date format must not
    # force a tenant to fork the whole UI-policy group.
    override_datetime = models.BooleanField(default=False)
    date_format = models.CharField(
        max_length=16,
        choices=DeploymentSettings.DATE_FORMAT_CHOICES,
        default="YYYY-MM-DD",
    )
    time_style = models.CharField(
        max_length=4, choices=DeploymentSettings.TIME_STYLE_CHOICES, default="24h"
    )
    display_timezone = models.CharField(max_length=64, blank=True, default="")
    one_timezone = models.BooleanField(default=False, db_default=False)

    # ─── email digest (mirrors DeploymentSettings; own override group) ────
    override_digest = models.BooleanField(default=False)
    digest_enabled = models.BooleanField(default=False)
    digest_frequency = models.CharField(
        max_length=8,
        choices=DeploymentSettings.DIGEST_FREQUENCY_CHOICES,
        default="weekly",
    )
    digest_weekday = models.PositiveSmallIntegerField(default=0)
    digest_recipients = models.TextField(blank=True, default="")
    # Certificate digest (mirrors DeploymentSettings; shares override_digest).
    cert_digest_enabled = models.BooleanField(default=False)
    cert_digest_recipients = models.TextField(blank=True, default="")
    # Per-tenant send bookkeeping - used regardless of override, so each tenant
    # is gated independently even when they share the deployment schedule.
    digest_last_run = models.DateTimeField(null=True, blank=True)
    cert_digest_last_run = models.DateTimeField(null=True, blank=True)

    # ─── LDAP / Active Directory (mirrors DeploymentSettings) ──────────────
    ldap_enabled = models.BooleanField(default=False)
    ldap_server_uri = models.CharField(max_length=255, blank=True, default="")
    ldap_start_tls = models.BooleanField(default=False)
    ldap_ignore_cert = models.BooleanField(default=False)
    ldap_bind_dn = models.CharField(max_length=255, blank=True, default="")
    ldap_user_search_base = models.CharField(max_length=255, blank=True, default="")
    ldap_user_search_filter = models.CharField(
        max_length=255, blank=True, default="(sAMAccountName=%(user)s)"
    )
    ldap_attr_first_name = models.CharField(
        max_length=64, blank=True, default="givenName"
    )
    ldap_attr_last_name = models.CharField(max_length=64, blank=True, default="sn")
    ldap_attr_email = models.CharField(max_length=64, blank=True, default="mail")
    ldap_group_search_base = models.CharField(max_length=255, blank=True, default="")
    ldap_group_type = models.CharField(
        max_length=16,
        choices=DeploymentSettings.LDAP_GROUP_TYPE_CHOICES,
        default="ad",
    )
    ldap_require_group = models.CharField(max_length=255, blank=True, default="")
    # Email-style suffixes ("corp.com") - a "user@corp.com" login routes
    # straight (and only) to THIS tenant's directory, searched as "user"; the
    # Django username keeps the full user@domain form so it can't collide with
    # bare local/deployment usernames.
    ldap_login_domains = models.JSONField(default=list, blank=True)

    # Fernet-encrypted {"password": smtp, "ldap_bind_password": ...}.
    secrets = EncryptedJSONField(default=dict, blank=True)

    # ─── rack capacity levels ──────────────────────────────────────────────
    # Where space, power and port fill turns amber and red on the racks
    # table, the rack page, floor plans and the site Capacity tab. Tenant
    # only - there is no deployment value to inherit. Read through
    # ``core.effective_settings.capacity_thresholds``.
    capacity_warn_pct = models.PositiveSmallIntegerField(
        default=80, db_default=80,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text="Above this share of capacity a rack is filling up.",
    )
    capacity_critical_pct = models.PositiveSmallIntegerField(
        default=95, db_default=95,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text="Above this share a rack is full.",
    )

    # ─── support coverage (#421) ───────────────────────────────────────────
    # Coverage ending within this many days reads as Expiring. Tenant only,
    # like the capacity levels. Read through
    # ``core.effective_settings.coverage_warning_days``.
    coverage_warning_days = models.PositiveSmallIntegerField(
        default=90, db_default=90,
        validators=[MinValueValidator(1), MaxValueValidator(730)],
        help_text="Coverage ending within this many days reads as Expiring.",
    )

    # ─── floor-plan cable lengths ──────────────────────────────────────────
    # The rules a cable's length is worked out from its route by. Tenant
    # only, like the capacity levels. Read through
    # ``core.effective_settings.cable_length_rules``.
    cable_slack_pct = models.PositiveSmallIntegerField(
        default=10, db_default=10,
        validators=[MaxValueValidator(100)],
        help_text="Added to a route's length for dressing and termination.",
    )
    cable_service_loop_mm = models.PositiveIntegerField(
        default=0, db_default=0,
        validators=[MaxValueValidator(20000)],
        help_text="A service loop left at each end, in millimetres.",
    )
    cable_length_step_mm = models.PositiveIntegerField(
        default=500, db_default=500,
        validators=[MaxValueValidator(10000)],
        help_text="Lengths round up to a multiple of this. 0: to the millimetre.",
    )
    cable_standalone_height_mm = models.PositiveIntegerField(
        default=0, db_default=0,
        validators=[MaxValueValidator(20000)],
        help_text="Port height of a device standing on its own tile, in millimetres.",
    )
    # ─── cable ways in racks (api.cable_ways) ───────────────────────────────
    # Whether a worked-out way through a rack waits to be accepted (propose)
    # or is recorded straight away (record). Tenant only. Read through
    # ``core.effective_settings.cable_ways_mode``.
    CABLE_WAYS_CHOICES = [("propose", "Propose"), ("record", "Record automatically")]
    cable_ways_mode = models.CharField(
        max_length=8, choices=CABLE_WAYS_CHOICES, default="propose", db_default="propose",
        help_text="Propose a cable's way through a rack, or record it automatically.",
    )

    # ─── document file types (#545) ─────────────────────────────────────────
    # Extensions a document upload may have on top of the built-in list
    # (api.document_files), lowercase without the dot. Tenant only. A refused
    # type (executables, scripts, HTML, SVG) is never accepted, listed or not.
    document_extra_extensions = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
        help_text="File extensions documents may have besides the built-in ones.",
    )

    # ─── stored device configs (integrations.DeviceConfigVersion) ──────────
    # How long a device's stored config versions are kept. Either, both or
    # neither; empty keeps everything. The newest version per device is never
    # deleted. Tenant only. Applied daily by ``prune_stored_configs``.
    config_retention_days = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(36500)],
        help_text="Delete stored config versions older than this many days.",
    )
    config_retention_versions = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(10000)],
        help_text="Keep at most this many stored config versions per device.",
    )

    # ─── first-run onboarding ──────────────────────────────────────────────
    # Per-tenant bookkeeping (like digest_last_run) - not an inheritable
    # override. Set once the first-run wizard is completed or skipped, so it
    # never pops up again for this tenant.
    onboarding_dismissed = models.BooleanField(default=False)
    # What the setup wizard asked the tenant (core/setup.py): ``interests``
    # (the Use step, tailors the getting-started list), ``netbox_import``
    # (adds the import to the list) and ``checklist_dismissed`` (ids of the
    # users who closed the getting-started list in this tenant).
    onboarding_state = models.JSONField(default=dict, blank=True, db_default={})

    # ─── report cover page (api/reports/cover.py) ───────────────────────────
    # The look of every PDF report's cover in this tenant. The uploaded
    # image is kept in the row, not under /media/: media is served without
    # a session, and an upload may be an SVG (sanitised, but still never
    # served from the app's origin).
    COVER_STYLE_CHOICES = [
        ("waves", "Waves"),
        ("plain", "Plain colour"),
        ("upload", "Your upload"),
        ("none", "None"),
    ]
    report_cover_style = models.CharField(
        max_length=10, choices=COVER_STYLE_CHOICES, default="waves", db_default="waves",
        help_text="The full-page background behind the cover's text.",
    )
    report_cover_horizon = models.CharField(
        max_length=7, default="#063d66", db_default="#063d66",
        help_text="The darkest colour of the waves; the plain background's colour.",
    )
    report_cover_wave = models.CharField(
        max_length=7, default="#0b6fb0", db_default="#0b6fb0",
        help_text="The waves' mid tones.",
    )
    report_cover_crest = models.CharField(
        max_length=7, default="#ffffff", db_default="#ffffff",
        help_text="The light the crests catch.",
    )
    report_cover_image = models.BinaryField(
        blank=True, default=b"", db_default=b"", editable=False,
        help_text="The uploaded cover image: PNG, JPEG or sanitised SVG.",
    )
    report_cover_image_type = models.CharField(
        max_length=20, blank=True, default="", db_default="", editable=False,
    )

    # The starter sensitivity labels (api/sensitivity.py) are seeded once:
    # a label the tenant deletes stays deleted on the next bootstrap.
    sensitivity_labels_seeded = models.BooleanField(
        default=False, db_default=False, editable=False,
    )

    class Meta:
        verbose_name = "tenant settings"
        verbose_name_plural = "tenant settings"

    def __str__(self) -> str:
        return f"Settings for {self.tenant.name}"

    @property
    def override_ui(self) -> bool:
        """The switch the API had for object numbers and device fields
        together, before each got its own."""
        return self.override_human_ids and self.override_device_fields

    @classmethod
    def for_tenant(cls, tenant) -> "TenantSettings":
        from . import looking

        if looking.active():  # a read that must not write
            return cls.objects.filter(tenant=tenant).first() or cls(tenant=tenant)
        obj, _ = cls.objects.get_or_create(tenant=tenant)
        return obj


class SiteSettings(SettingsRow):
    """Per-SITE settings overrides - the third layer (site → tenant →
    deployment), for orgs whose sites run their own IT.

    v1 carries only the email group. Field names mirror ``DeploymentSettings``
    exactly (like ``TenantSettings``) so ``build_email_connection`` accepts
    any of the three unchanged. Editing is gated by ``allow_site_settings``
    (the separation group) + site-admin qualification - see
    ``core.site_settings``.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.OneToOneField(
        "api.Site", on_delete=models.CASCADE, related_name="settings"
    )

    override_email = models.BooleanField(default=False)
    email_enabled = models.BooleanField(default=False)
    smtp_host = models.CharField(max_length=255, blank=True, default="")
    smtp_port = models.PositiveIntegerField(default=587)
    smtp_security = models.CharField(
        max_length=8, choices=DeploymentSettings.SECURITY_CHOICES, default="starttls"
    )
    smtp_username = models.CharField(max_length=255, blank=True, default="")
    email_from = models.CharField(max_length=255, blank=True, default="")

    # Fernet-encrypted {"password": smtp}.
    secrets = EncryptedJSONField(default=dict, blank=True)

    # Told about deliveries to this site besides its local IT
    # (deliveries.notify). The mailbox gets only what is safe outside.
    delivery_users = models.ManyToManyField(
        "auth.User", blank=True, related_name="+")
    delivery_groups = models.ManyToManyField(
        "auth.Group", blank=True, related_name="+")
    delivery_mailbox = models.EmailField(blank=True, default="", db_default="")

    class Meta:
        verbose_name = "site settings"
        verbose_name_plural = "site settings"

    def __str__(self) -> str:
        return f"Settings for site {self.site.name}"

    @classmethod
    def for_site(cls, site) -> "SiteSettings":
        from . import looking

        if looking.active():  # a read that must not write
            return cls.objects.filter(site=site).first() or cls(site=site)
        obj, _ = cls.objects.get_or_create(site=site)
        return obj


class Notification(TimestampedModel):
    """One in-app notification for one user - what the topbar bell lists.

    Written by event producers (task assigned/queued/commented/@mentioned so
    far; ``kind`` leaves room for more) alongside their emails: the bell always
    hears, the mail respects the user's notify_* preferences. Rows are pruned
    per user on write, so this never needs a retention job.
    """

    from django.conf import settings as _settings

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        _settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="app_notifications",
    )
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, null=True, blank=True,
        related_name="app_notifications",
    )
    kind = models.CharField(max_length=32)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True, default="")
    #: SPA path to open ("/planning/<board>/tasks/<task>"), not a full URL.
    url = models.CharField(max_length=300, blank=True, default="")
    actor_name = models.CharField(max_length=150, blank=True, default="")
    read_at = models.DateTimeField(null=True, blank=True)

    #: Newest rows a user keeps; older ones are pruned on write.
    KEEP = 200

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "read_at", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.kind} → {self.user_id}: {self.title}"

    @classmethod
    def push(cls, users, *, kind, title, body="", url="", tenant=None, actor=None):
        """Create one row per user and prune each inbox to :attr:`KEEP`."""
        actor_name = actor.get_username() if actor else ""
        for user in users:
            cls.objects.create(
                user=user, tenant=tenant, kind=kind, title=title[:200],
                body=body[:500], url=url[:300], actor_name=actor_name[:150],
            )
            stale = cls.objects.filter(user=user).values_list("pk", flat=True)[
                cls.KEEP:
            ]
            if stale:
                cls.objects.filter(pk__in=list(stale)).delete()
