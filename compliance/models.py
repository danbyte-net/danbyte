"""Compliance / data-policy rules.

User-defined rules that assert a property over a model's rows (e.g. "every
active prefix must have a description", "prod IPs must carry the `monitored`
tag"). Evaluated on demand by ``compliance.engine``; violations are computed,
not stored, so rules always reflect current data.

No rule is ever added by itself. ``compliance.packs`` holds ready-made rules a
tenant may add; the copies are ordinary rules that remember what the pack gave
them.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models

from core.models import SettingsRow, Tenant, TimestampedModel

from .eol_sources import CUSTOM


class CheckType(models.TextChoices):
    REQUIRED = "required", "Field must be set"
    FORBIDDEN = "forbidden", "Field must be empty"
    REGEX = "regex", "Field must match a pattern"
    REQUIRED_TAG = "required_tag", "Must carry a tag"
    REQUIRED_CF = "required_cf", "Custom field must be set"
    EOL_STATUS = "eol_status", "End-of-life status"
    COVERAGE = "coverage", "Support coverage"
    SOFTWARE_TARGET = "software_target", "Software target"
    EXPRESSION = "expression", "Conditions"
    VULNERABILITIES = "vulnerabilities", "Known vulnerabilities"
    UPLINKS = "uplinks", "Uplinks"
    POWER_FEEDS = "power_feeds", "Power on two feeds"
    SINGLE_POINT = "single_point", "Single point of failure"
    CONFIG = "config", "Configuration"


#: The single-field checks from before conditions. They keep working; the
#: rule form offers to convert them to conditions.
LEGACY_CHECKS = ("required", "forbidden", "regex", "required_tag", "required_cf")


#: The checks on how things are connected (#580, ``compliance.connections``).
#: They follow cables and dependencies over the whole tenant, so a background
#: run works them out and stores the result per object.
CONNECTION_CHECKS = ("uplinks", "power_feeds", "single_point")

#: The one object type each of them judges.
CONNECTION_OBJECT_TYPE = {"uplinks": "device", "power_feeds": "device", "single_point": "site"}


class EolFailOn(models.TextChoices):
    """What an ``eol_status`` rule fails on (#8)."""

    EOL = "eol", "End of life"
    ENDING = "ending", "Support ending or ended"
    UNKNOWN = "unknown", "No end-of-life data"


class CoverageFailOn(models.TextChoices):
    """What a ``coverage`` rule fails on (#421)."""

    EXPIRED = "expired", "Expired or not covered"
    EXPIRING = "expiring", "Expiring, expired or not covered"
    #: Cover that ended; a device that never had any passes (#580).
    LAPSED = "lapsed", "Expired"


class VulnFailOn(models.TextChoices):
    """What a ``vulnerabilities`` rule fails on (#451): an open match no
    exception covers, of a record that meets this."""

    KEV = "kev", "In CISA KEV"
    FIX_FIRST = "fix_first", "Priority fix first"
    HIGH = "high", "Priority high or fix first"
    CVSS = "cvss", "CVSS score at or over"


class Severity(models.TextChoices):
    CRITICAL = "critical", "Critical"
    WARNING = "warning", "Warning"
    INFO = "info", "Info"


# Object types a rule can target → the friendly label shown in the UI.
OBJECT_TYPES = {
    "prefix": "Prefix",
    "ipaddress": "IP address",
    "device": "Device",
    "vlan": "VLAN",
    "vrf": "VRF",
    "site": "Site",
    "virtualmachine": "Virtual machine",
}

# Object types an ``eol_status`` rule can target: the ones that carry a
# platform. The status is their platform's end-of-life mapping (#8).
EOL_OBJECT_TYPES = ("device", "virtualmachine")

# Object types a ``coverage`` rule can target: devices carry support coverage
# (#421).
COVERAGE_OBJECT_TYPES = ("device",)

# Object types a ``software_target`` rule can target: the ones that carry a
# software version and a platform (#395).
SOFTWARE_TARGET_OBJECT_TYPES = ("device", "virtualmachine")

# Object types a ``vulnerabilities`` rule can target: the hosts matches are
# kept for (#451).
VULN_OBJECT_TYPES = ("device", "virtualmachine")

# Object types a ``config`` rule can target: the ones with a configuration (#464).
CONFIG_OBJECT_TYPES = ("device", "virtualmachine")

#: What a ``config`` rule asks (``compliance.config_match.Asked``).
CONFIG_FIELDS = ("config_has", "config_has_not", "config_block", "config_block_if",
                 "config_regex")


class ComplianceRule(TimestampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="compliance_rules"
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    # Operator-authored Markdown "how to fix" guide, rendered wherever the
    # rule's violations are shown (rule detail, per-device compliance page).
    remediation = models.TextField(
        blank=True,
        default="",
        help_text="Markdown remediation guide shown alongside violations.",
    )
    enabled = models.BooleanField(default=True)
    severity = models.CharField(
        max_length=8, choices=Severity.choices, default=Severity.WARNING
    )

    #: The types the rule applies to, in the order picked.
    object_types = ArrayField(
        models.CharField(max_length=20), default=list, blank=True,
        db_default=models.Value([], ArrayField(models.CharField(max_length=20))),
    )
    #: ``object_types[0]``, kept for ordering and older API readers.
    object_type = models.CharField(
        max_length=20, help_text="Which model the rule applies to."
    )
    #: Which objects the rule judges (``core.expressions`` AST); null = all
    #: of its types.
    scope = models.JSONField(null=True, blank=True)
    #: What an ``expression`` check requires of each object in scope.
    condition = models.JSONField(null=True, blank=True)
    check_type = models.CharField(max_length=16, choices=CheckType.choices)

    # Check params - interpreted by the engine per check_type:
    #   required / forbidden / regex  → {"field": "description", "pattern": "..."}
    #   required_tag                  → {"tag": "monitored"}
    #   required_cf                   → {"cf_key": "owner"}
    field = models.CharField(max_length=64, blank=True, default="")
    pattern = models.CharField(max_length=255, blank=True, default="")
    tag = models.CharField(max_length=100, blank=True, default="")
    cf_key = models.CharField(max_length=64, blank=True, default="")
    #   eol_status                    → {"eol_fail_on": "ending"}
    eol_fail_on = models.CharField(
        max_length=8, choices=EolFailOn.choices, blank=True, default="",
        db_default="",
    )
    #   coverage                      → {"coverage_fail_on": "expired",
    #                                    "tag": optional - only devices with it}
    coverage_fail_on = models.CharField(
        max_length=8, choices=CoverageFailOn.choices, blank=True, default="",
        db_default="",
    )
    #   software_target               → {"fail_on_unknown": false} - a blank
    #                                    software version fails too (#395)
    fail_on_unknown = models.BooleanField(default=False, db_default=False)
    #   eol_status                    → {"include_software": false} - a device
    #                                    or VM also fails on its installed
    #                                    software (#436)
    include_software = models.BooleanField(default=False, db_default=False)
    #   vulnerabilities               → {"vuln_fail_on": "cvss", "cvss_min": 9.0}
    vuln_fail_on = models.CharField(
        max_length=12, choices=VulnFailOn.choices, blank=True, default="",
        db_default="",
    )
    cvss_min = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    #: Also on a match by the version of a banner alone, which may be patched.
    vuln_version_only = models.BooleanField(default=False, db_default=False)
    #   uplinks                       → {"min_count": 2, "uplink_roles": [role
    #                                    ids], "count_members": false}
    min_count = models.PositiveSmallIntegerField(null=True, blank=True)
    uplink_roles = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
        help_text="Device roles a far end must have to count as an uplink.",
    )
    count_members = models.BooleanField(
        default=False, db_default=False,
        help_text="Members of one stack count as devices of their own.",
    )
    #   config                        → {"config_has": lines, "config_has_not": lines,
    #                                    "config_block": "interface Gigabit*",
    #                                    "config_block_if": "switchport mode access",
    #                                    "config_regex": false}. Never with a secret in
    #                                    them (``compliance.config_match.problems``)
    config_has = models.TextField(
        blank=True, default="", db_default="",
        help_text="Lines the configuration must have.")
    config_has_not = models.TextField(
        blank=True, default="", db_default="",
        help_text="Lines the configuration must not have.")
    config_block = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        help_text="Look in each block that starts with this line; blank: in the whole "
                  "configuration.")
    config_block_if = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        help_text="Only in blocks that have this line.")
    config_regex = models.BooleanField(
        default=False, db_default=False,
        help_text="The lines are regular expressions, each for one whole line.")

    #: A change set, or a planned change, that would make an object newly fail
    #: this rule is not put live (``compliance.whatif``).
    blocks = models.BooleanField(default=False, db_default=False)

    # A connection check's last run: when, and the rule it ran (its
    # ``connections.spec_of``). Written by UPDATE, out of the change log.
    checked_at = models.DateTimeField(null=True, blank=True, editable=False)
    checked_spec = models.CharField(
        max_length=16, blank=True, default="", db_default="", editable=False)

    # A copy of a pack's rule (#580): which one, and what the pack last gave
    # it, so an update tells the pack's values from ones edited here.
    pack = models.CharField(max_length=32, blank=True, default="", db_default="",
                            editable=False)
    pack_rule = models.CharField(max_length=48, blank=True, default="", db_default="",
                                 editable=False)
    #: ``{"spec": hash of the pack's rule, "values": {field: value}}``.
    pack_state = models.JSONField(null=True, blank=True, editable=False)

    #: Tags a device or VM carries while it fails the rule (#616), put there with
    #: what ``fail_tags_by`` may change.
    fail_tags = models.ManyToManyField("core.Tag", blank=True, related_name="failing_rules")
    #: And while it passes: only where that was checked, never where nobody knows.
    pass_tags = models.ManyToManyField("core.Tag", blank=True, related_name="passing_rules")
    fail_tags_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+", editable=False)
    #: Made from this tag rule with *Also not allowed*, and follows it until somebody
    #: changes what it looks for (:mod:`compliance.not_allowed`).
    tag_rule = models.OneToOneField(
        "compliance.TagRule", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="not_allowed", editable=False)
    #: The entry of :mod:`compliance.ready_made` it was added from.
    ready_made = models.CharField(max_length=32, blank=True, default="", db_default="",
                                  editable=False)

    class Meta:
        ordering = ["object_type", "name"]
        indexes = [models.Index(fields=["tenant", "enabled"])]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "pack", "pack_rule"], condition=~models.Q(pack=""),
                name="uniq_compliancerule_pack_rule",
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.object_type})"

    def save(self, *args, **kwargs):
        # The two type columns agree: a write naming only the old single type
        # gets the list, and the list's first type is the single one.
        if not self.object_types and self.object_type:
            self.object_types = [self.object_type]
        if self.object_types:
            self.object_type = self.object_types[0]
        super().save(*args, **kwargs)

    @property
    def types(self) -> list[str]:
        """The rule's object types; a row from before 0009 reads its one."""
        return list(self.object_types or ([self.object_type] if self.object_type else []))


class ComplianceResult(models.Model):
    """What a connection check (#580) or a configuration rule (#464) last found
    for one object: machine data, replaced by every run and never edited."""

    class State(models.TextChoices):
        FAILED = "failed", "Failed"
        #: Not enough is documented to say.
        UNKNOWN = "unknown", "Unknown"
        PASSED = "passed", "Passed"

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    rule = models.ForeignKey(
        ComplianceRule, on_delete=models.CASCADE, related_name="results")
    object_type = models.CharField(max_length=20)
    object_id = models.UUIDField()
    state = models.CharField(max_length=8, choices=State.choices)
    #: What the result's sentence is built from when it is read
    #: (``connections.sentences``): ids and counts, never names, so a reader
    #: is told only about what they may view. Of a configuration rule: lines
    #: with their secrets hidden (``config_rules.facts_of``), for who has view
    #: config on the object.
    facts = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["rule", "object_id"], name="uniq_complianceresult_rule_object")
        ]
        indexes = [models.Index(fields=["rule", "state"]),
                   models.Index(fields=["tenant", "object_id"])]


class ConfigRead(models.Model):
    """What the configuration rules last read of one device or VM, and whether to read it
    again (#464, ``compliance.config_rules``). Machine data. The configuration itself is
    never stored."""

    class Source(models.TextChoices):
        OXIDIZED = "oxidized", "Oxidized"
        REPORT = "report", "Reported"
        STORED = "stored", "Stored"

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    object_type = models.CharField(max_length=20)
    object_id = models.UUIDField()
    source = models.CharField(max_length=10, choices=Source.choices, blank=True, default="")
    #: When the device had this configuration.
    config_at = models.DateTimeField(null=True, blank=True)
    #: Which backup it was: the same one isn't read again by itself.
    mark = models.CharField(max_length=64, blank=True, default="")
    checked_at = models.DateTimeField(null=True, blank=True)
    #: Which text it was (``core.text_id``), and where in it each rule fails:
    #: ``config_rules.marks_of`` by rule id. Line numbers, and lines of the rules.
    text_id = models.CharField(max_length=64, blank=True, default="", db_default="")
    marks = models.JSONField(blank=True, default=dict, db_default=models.Value(
        {}, output_field=models.JSONField()))
    #: Why it can't be read (``config_rules.PROBLEMS``); blank when it was.
    problem = models.CharField(max_length=16, blank=True, default="")
    #: Asked to be read again: when. A later question isn't lost to a job at work.
    due_at = models.DateTimeField(null=True, blank=True)
    #: When a job took it, so that no other does.
    taken_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "object_type", "object_id"], name="uniq_configread_object")
        ]
        indexes = [models.Index(
            fields=["tenant", "due_at"], name="configread_due",
            condition=models.Q(due_at__isnull=False))]


class ComplianceRun(models.Model):
    """A tenant's background run of its connection checks; one row, one run
    at a time (``compliance.runs``)."""

    IDLE, QUEUED, RUNNING, OK, FAILED = "idle", "queued", "running", "ok", "failed"

    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, primary_key=True, related_name="+")
    status = models.CharField(max_length=8, default=IDLE)
    #: Which worker holds the run; one that lost it writes nothing more.
    token = models.UUIDField(null=True, blank=True)
    #: Asked for again while running: another run follows.
    again = models.BooleanField(default=False)
    requested_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    #: Moved forward while the run works, so a dead one shows.
    beat_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=255, blank=True, default="")


class CompliancePack(TimestampedModel):
    """What a tenant decided about one rule pack (``compliance.packs``), so a
    rule it deleted is never added back and one it left out is not offered as
    new."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="compliance_packs"
    )
    pack = models.CharField(max_length=32)
    #: Keys of the pack's rules the tenant has been shown, and of those ever
    #: added.
    offered = models.JSONField(default=list, blank=True)
    added = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["pack"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "pack"], name="uniq_compliancepack_tenant_pack"
            )
        ]

    def __str__(self) -> str:
        return self.pack


class CompliancePlace(TimestampedModel):
    """What a tenant has at a place that rule packs name (``compliance.places``):
    which device roles are its access switches. For every pack that names it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="compliance_places"
    )
    #: ``places.Place.key``.
    place = models.CharField(max_length=48)
    #: Ids in the catalog of the place's kind.
    chosen = models.JSONField(default=list, blank=True, db_default=[])
    #: The tenant has no such thing: rules that need it stay out.
    none = models.BooleanField(default=False, db_default=False)

    class Meta:
        ordering = ["place"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "place"], name="uniq_complianceplace_tenant_place"
            )
        ]

    def __str__(self) -> str:
        return self.place


# ─── End-of-life data (#8) ───────────────────────────────────────────────────
# Opt-in, deployment-wide. A deployment admin switches it on and picks the
# sources; the fetched catalog (EolProduct) is cached data, not seed data, and
# nothing maps a platform until someone picks the product and cycle for it.


class EolSettings(SettingsRow):
    """Deployment-wide end-of-life settings (singleton, ``pk=1``)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    enabled = models.BooleanField(default=False)
    #: Source keys (``compliance.eol_sources``) a refresh fetches.
    sources = models.JSONField(default=list, blank=True)
    #: ``{source key: base URL}``. Blank uses the source's public URL; a
    #: mirror or proxy goes here.
    source_urls = models.JSONField(default=dict, blank=True)
    warning_days = models.PositiveSmallIntegerField(
        default=180,
        help_text="End of life within this many days reads as Support ending.",
    )
    last_refresh_at = models.DateTimeField(null=True, blank=True)
    #: "" · queued · running · ok · failed
    last_refresh_status = models.CharField(max_length=8, blank=True, default="")
    last_refresh_error = models.TextField(blank=True, default="")
    #: online · import
    last_refresh_via = models.CharField(max_length=8, blank=True, default="")

    class Meta:
        verbose_name = "end-of-life settings"
        verbose_name_plural = "end-of-life settings"

    @classmethod
    def load(cls) -> EolSettings:
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self) -> str:
        return "End-of-life settings"


#: ``EolProduct.source`` of a product a tenant entered by hand.
CUSTOM_SOURCE = CUSTOM


class EolProduct(TimestampedModel):
    """One product with its release cycles. A source's product (``tenant``
    NULL) is the catalog as last fetched or imported, deployment-wide: the
    catalog is public data. A custom product (``source="custom"``) belongs
    to one tenant, is entered by hand, and no refresh or import touches it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    #: NULL for a source's product; the owner of a custom one.
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="eol_products",
        null=True, blank=True,
    )
    source = models.CharField(max_length=32)
    name = models.CharField(max_length=128)
    label = models.CharField(max_length=200, blank=True, default="")
    category = models.CharField(max_length=64, blank=True, default="")
    aliases = models.JSONField(default=list, blank=True)
    #: Normalised cycles, newest first: ``{name, label, release_date,
    #: support_until, eol_date, extended_until, eol, lts, latest}``.
    releases = models.JSONField(default=list, blank=True)
    #: A custom product's page and notes.
    link = models.URLField(max_length=500, blank=True, default="", db_default="")
    notes = models.TextField(blank=True, default="", db_default="")

    class Meta:
        ordering = ["source", "name"]
        verbose_name = "end-of-life product"
        constraints = [
            models.UniqueConstraint(
                fields=["source", "name"], condition=models.Q(tenant__isnull=True),
                name="uniq_eolproduct_catalog_source_name",
            ),
            models.UniqueConstraint(
                fields=["tenant", "name"],
                condition=models.Q(tenant__isnull=False),
                name="uniq_eolproduct_tenant_name",
            ),
            models.CheckConstraint(
                condition=(
                    (models.Q(tenant__isnull=True) & ~models.Q(source=CUSTOM_SOURCE))
                    | models.Q(tenant__isnull=False, source=CUSTOM_SOURCE)
                ),
                name="eolproduct_custom_has_tenant",
            ),
        ]

    def __str__(self) -> str:
        return self.label or self.name


class EolMapping(TimestampedModel):
    """A platform's or an application's end-of-life product and cycle, with
    the cycle's facts as of the last refresh. Scoped like its subject: same
    tenant. A platform has one; an application has one per cycle its installs
    run (#436), made and dropped with the installs."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="eol_mappings"
    )
    platform = models.OneToOneField(
        "api.Platform", on_delete=models.CASCADE, related_name="eol_mapping",
        null=True, blank=True,
    )
    application = models.ForeignKey(
        "api.Application", on_delete=models.CASCADE, related_name="eol_mappings",
        null=True, blank=True,
    )
    source = models.CharField(max_length=32)
    product = models.CharField(max_length=128)
    cycle = models.CharField(max_length=64)
    release_date = models.DateField(null=True, blank=True)
    #: End of active support (bug fixes).
    support_until = models.DateField(null=True, blank=True)
    #: End of life - security fixes stop.
    eol_date = models.DateField(null=True, blank=True)
    #: The source's own end-of-life flag, for a cycle without a date.
    eol_reached = models.BooleanField(null=True, blank=True)
    lts = models.BooleanField(default=False)
    latest_version = models.CharField(max_length=64, blank=True, default="")
    #: When the facts were last taken from the catalog. Null = never.
    synced_at = models.DateTimeField(null=True, blank=True)
    #: The product or cycle is no longer in the catalog.
    missing = models.BooleanField(default=False)

    class Meta:
        ordering = ["product", "cycle"]
        indexes = [models.Index(fields=["source", "product"])]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(platform__isnull=False, application__isnull=True)
                    | models.Q(platform__isnull=True, application__isnull=False)
                ),
                name="eolmapping_one_subject",
            ),
            models.UniqueConstraint(
                fields=["application", "cycle"], name="uniq_eolmapping_application_cycle"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.product} {self.cycle}"


# ─── Triage (0.19) ───────────────────────────────────────────────────────────
# Violations are computed, never stored; what an operator decides about one is.
# One row per (rule, object): acknowledged, snoozed until a time, or both. The
# evaluation reads these back and marks each violation open, acknowledged or
# snoozed. Clearing the row returns the violation to open. An acknowledgement
# covers one occurrence: an evaluation that finds the object passing clears it
# (engine.clear_passed_acknowledgements); a snooze keeps to its date. An
# acknowledgement may carry an end date, after which it reads as open.


class ComplianceTriage(TimestampedModel):
    """An operator's decision about one rule failing one object."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="compliance_triage"
    )
    rule = models.ForeignKey(
        ComplianceRule, on_delete=models.CASCADE, related_name="triage"
    )
    object_type = models.CharField(max_length=20)
    object_id = models.UUIDField()
    object_repr = models.CharField(max_length=120, blank=True, default="")
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    #: When the acknowledgement ends; null = while the violation lasts.
    acknowledged_until = models.DateTimeField(null=True, blank=True)
    snoozed_until = models.DateTimeField(null=True, blank=True)
    snoozed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    note = models.CharField(max_length=255, blank=True, default="", db_default="")

    class Meta:
        ordering = ["rule", "object_repr"]
        constraints = [
            models.UniqueConstraint(
                fields=["rule", "object_id"], name="uniq_compliancetriage_rule_object"
            )
        ]
        indexes = [models.Index(fields=["tenant", "rule"])]

    def __str__(self) -> str:
        return f"{self.object_repr or self.object_id} · {self.rule.name}"


class TagRule(TimestampedModel):
    """Tags devices and VMs by what they have (:mod:`compliance.auto_tags`, #616).

    ``condition`` is a compliance expression. Each step adds its own tags; with
    versions the first step that fits a host wins."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="tag_rules")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="", db_default="")
    enabled = models.BooleanField(default=True, db_default=True)
    #: ``device``, ``virtualmachine`` or both.
    object_types = ArrayField(models.CharField(max_length=20), default=list)
    condition = models.JSONField()
    #: The tag stays when the rule no longer matches.
    keep = models.BooleanField(default=False, db_default=False)
    #: The tag also goes from a host where somebody set it by hand.
    take_over = models.BooleanField(default=False, db_default=False)
    #: Who saved it last: it reaches the hosts this person may change, asked anew at
    #: every run. Without one it stands still.
    runs_as = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+", editable=False)
    #: The entry of :mod:`compliance.ready_made` it was added from.
    ready_made = models.CharField(max_length=32, blank=True, default="", db_default="",
                                  editable=False)
    #: Bookkeeping, by UPDATE (out of the change log).
    checked_at = models.DateTimeField(null=True, blank=True, editable=False)
    error = models.CharField(max_length=300, blank=True, default="", db_default="",
                             editable=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_tagrule_tenant_name"),
        ]

    def __str__(self) -> str:
        return self.name


class TagRuleStep(models.Model):
    """The tags of a rule, or of one range of versions in it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rule = models.ForeignKey(TagRule, on_delete=models.CASCADE, related_name="steps")
    position = models.PositiveSmallIntegerField(default=0, db_default=0)
    #: A version condition (:mod:`compliance.version_match`); None without versions.
    version = models.JSONField(null=True, blank=True)
    tags = models.ManyToManyField("core.Tag", blank=True, related_name="rule_steps")

    class Meta:
        ordering = ["position"]


def _one_host():
    return (models.Q(device__isnull=False, virtual_machine__isnull=True)
            | models.Q(device__isnull=True, virtual_machine__isnull=False))


class TagRuleException(models.Model):
    """A host a rule leaves alone: "Don't tag this host"."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rule = models.ForeignKey(TagRule, on_delete=models.CASCADE, related_name="exceptions")
    device = models.ForeignKey("api.Device", on_delete=models.CASCADE, null=True, blank=True,
                               related_name="+")
    virtual_machine = models.ForeignKey("api.VirtualMachine", on_delete=models.CASCADE,
                                        null=True, blank=True, related_name="+")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=_one_host(), name="tagruleexception_one_host"),
            models.UniqueConstraint(fields=["rule", "device", "virtual_machine"],
                                    nulls_distinct=False, name="uniq_tagruleexception"),
        ]


class AutomaticTag(models.Model):
    """A tag a rule put on a host, one row per rule that wants it there. The tag goes
    with its last row; a tag set by hand has none."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    tag = models.ForeignKey("core.Tag", on_delete=models.CASCADE, related_name="+")
    device = models.ForeignKey("api.Device", on_delete=models.CASCADE, null=True, blank=True,
                               related_name="+")
    virtual_machine = models.ForeignKey("api.VirtualMachine", on_delete=models.CASCADE,
                                        null=True, blank=True, related_name="+")
    tag_rule = models.ForeignKey(TagRule, on_delete=models.CASCADE, null=True, blank=True,
                                 related_name="+")
    compliance_rule = models.ForeignKey(ComplianceRule, on_delete=models.CASCADE, null=True,
                                        blank=True, related_name="+")
    added_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=_one_host(), name="automatictag_one_host"),
            models.CheckConstraint(
                condition=(models.Q(tag_rule__isnull=False, compliance_rule__isnull=True)
                           | models.Q(tag_rule__isnull=True, compliance_rule__isnull=False)),
                name="automatictag_one_rule"),
            models.UniqueConstraint(
                fields=["tag", "device", "virtual_machine", "tag_rule", "compliance_rule"],
                nulls_distinct=False, name="uniq_automatictag"),
        ]


class TagCheckDue(models.Model):
    """A host that changed since the rules that set tags last looked at it. Written with
    the change, taken by the next check (:mod:`compliance.auto_tags`)."""

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    object_type = models.CharField(max_length=20)
    object_id = models.UUIDField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "object_type", "object_id"],
                                    name="uniq_tagcheckdue"),
        ]
