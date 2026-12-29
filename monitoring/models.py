"""Monitoring / check-engine data model.

A configurable, multi-protocol status/health-check engine for IPs and prefixes.
Users define reusable ``CheckTemplate`` rows, attach them to a target (an
``IPAddress`` or a ``Prefix``) via ``CheckAssignment``, and a scheduler runs
them as background jobs, recording ``CheckResult`` time-series, rolling the
current status up into ``CheckState``, and logging every change as a
``StateTransition``.

Design notes:

* **PK choice.** Config + roll-up rows (``CheckTemplate``, ``CheckAssignment``,
  ``CheckState``) keep the project-wide UUID convention. The two append-only,
  high-volume tables (``CheckResult``, ``StateTransition``) use ``BigAutoField``
  - they are written far more than they are referenced by id, a monotonic
  integer indexes better, and a time-range partition plan (see
  ``CheckResult.Meta``) is cleaner on an integer PK.
* **Target binding.** A check targets exactly one of {IPAddress, Prefix},
  modelled as two nullable FKs guarded by a ``CheckConstraint`` - the same
  "exactly one of N nullable FKs" pattern ``CableTermination`` already uses,
  preferred over a generic ``content_type`` so the FKs cascade and filter
  natively.
* **Secrets.** Public, inspectable config lives in ``params`` (JSONB). SNMP/SSH/
  Telnet credentials live in ``secret_params`` (``EncryptedJSONField``) and are
  never serialised back out of the API.
"""
from __future__ import annotations

import ipaddress
import hashlib
import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from core.models import (
    CustomFieldsMixin,
    TaggableMixin,
    Tenant,
    SettingsRow,
    TimestampedModel,
)

from . import policy_scopes
from .secrets import EncryptedJSONField


# ─── Choices ──────────────────────────────────────────────────────────────


class CheckKind(models.TextChoices):
    ICMP = "icmp", "ICMP (ping)"
    TCP = "tcp", "TCP port"
    UDP = "udp", "UDP port"
    HTTP = "http", "HTTP(S)"
    SNMP = "snmp", "SNMP"
    SSH = "ssh", "SSH"
    TELNET = "telnet", "Telnet"
    EXEC = "exec", "Script / exec"
    TLS_CERT = "tls_cert", "TLS certificate"


def check_kinds() -> list[tuple[str, str]]:
    """All selectable check kinds - the built-in enum plus any plugin-registered
    checker kinds (label falls back to the kind slug). The checker registry is
    the source of truth for what can actually run; this merges human labels in.
    """
    from monitoring.checkers import CHECKER_REGISTRY

    labels = dict(CheckKind.choices)
    out = list(CheckKind.choices)
    for kind in sorted(CHECKER_REGISTRY):
        if kind not in labels:
            # A registered checker may name itself. Optional, so a checker
            # written against an older Outpost release still registers - it
            # just reads as its slug.
            checker = CHECKER_REGISTRY[kind]
            out.append((kind, getattr(checker, "label", "") or kind))
    return out


class CheckStatus(models.TextChoices):
    UP = "up", "Up"
    DOWN = "down", "Down"
    DEGRADED = "degraded", "Degraded"
    UNKNOWN = "unknown", "Unknown"
    STALE = "stale", "Stale"
    SKIPPED = "skipped", "Skipped"


class ScheduleMode(models.TextChoices):
    FOLLOW_GLOBAL = "follow_global", "Follow global schedule"
    CUSTOM_ON = "custom_on", "Custom - always on"
    CUSTOM_OFF = "custom_off", "Custom - off"


# Named intervals mirror a common ping-monitor default. ``interval_seconds``
# on the template is the source of truth; this map powers a friendly picker and
# round-trips a chosen seconds value back to its label when one matches.
NAMED_INTERVALS: list[tuple[str, int]] = [
    ("5m", 300),
    ("15m", 900),
    ("30m", 1800),
    ("hourly", 3600),
    ("6h", 21600),
    ("12h", 43200),
    ("daily", 86400),
    ("weekly", 604800),
]


# ─── Templates & assignments ──────────────────────────────────────────────


class CheckTemplate(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A reusable check definition: what to run and how to judge the result.

    ``params`` holds kind-specific, non-secret config (port, oid, http path,
    expected status set, latency/degraded thresholds, …) validated per-kind by
    the checker's ``validate_params``. Credentials go in ``secret_params``,
    which is encrypted at rest and write-only over the API.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="check_templates"
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    kind = models.CharField(max_length=32, choices=CheckKind.choices)

    params = models.JSONField(
        default=dict,
        blank=True,
        help_text="Kind-specific, non-secret config (port, oid, path, "
        "expected_status, thresholds…). Validated per-kind.",
    )
    secret_params = EncryptedJSONField(
        help_text="Credentials (SNMP/SSH/Telnet). Encrypted at rest; never "
        "returned by the API.",
    )

    interval_seconds = models.PositiveIntegerField(
        default=300, help_text="How often the check runs, in seconds. With a fast "
        "interval set this is the fallback cadence when no fast lane can run it.",
    )
    # ─── the fast lane ────────────────────────────────────────────────────
    # Sub-minute checks do not go through the minute beat and the RQ workers;
    # a long-lived process (or the Outpost's own loop) probes them from an
    # in-memory schedule and writes only what matters: every status change at
    # once, and one aggregated sample per ``record_every_seconds``. That is
    # what keeps a one-second ping from writing 86,400 rows a day.
    interval_ms = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Fast-lane interval in milliseconds (200-59999). Empty = the "
        "check runs on the normal minute beat at interval_seconds.",
    )
    record_every_seconds = models.PositiveIntegerField(
        default=60,
        help_text="Fast lane: how often one aggregated result is recorded "
        "(min/avg/max latency and loss over the window). Status changes are "
        "always recorded at once.",
    )
    timeout_ms = models.PositiveIntegerField(
        default=2000, help_text="Per-attempt timeout in milliseconds."
    )
    retries = models.PositiveSmallIntegerField(
        default=0,
        help_text="Immediate retries on a failed attempt before recording a "
        "failure for this run.",
    )
    rise = models.PositiveSmallIntegerField(
        default=1, help_text="Consecutive successes required to transition to UP."
    )
    fall = models.PositiveSmallIntegerField(
        default=3, help_text="Consecutive failures required to transition to DOWN."
    )
    degraded_enabled = models.BooleanField(
        default=False,
        help_text="Evaluate the kind's degraded criteria (latency threshold, "
        "value mismatch, unexpected HTTP code) when reachable.",
    )
    enabled = models.BooleanField(default=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_check_templates",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_checktemplate_tenant_slug"
            )
        ]
        indexes = [models.Index(fields=["tenant", "kind"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"


class CheckAssignment(TimestampedModel):
    """Binds a ``CheckTemplate`` to one target - an IP or a prefix.

    Prefix assignments inherit down the prefix-containment tree to child IPs
    (``apply_to_children``), minus any IPs in ``exclusions``. A per-IP
    assignment overrides an inherited one of the same template, and an IP
    assignment with ``enabled=False`` disables an inherited check. See
    ``monitoring.resolver.resolve_effective_checks``.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="check_assignments"
    )
    template = models.ForeignKey(
        CheckTemplate, on_delete=models.CASCADE, related_name="assignments"
    )

    ip_address = models.ForeignKey(
        "api.IPAddress",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="check_assignments",
    )
    prefix = models.ForeignKey(
        "api.Prefix",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="check_assignments",
    )
    service = models.ForeignKey(
        "api.Service",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="check_assignments",
        help_text="Set when this assignment was spawned by a monitored Service, "
        "so it can be reconciled/torn down with the service. NULL = a manual "
        "assignment, never auto-removed.",
    )

    schedule_mode = models.CharField(
        max_length=16,
        choices=ScheduleMode.choices,
        default=ScheduleMode.FOLLOW_GLOBAL,
    )
    overrides = models.JSONField(
        default=dict,
        blank=True,
        help_text="Per-assignment overrides of the template - recognised keys: "
        "interval_seconds, timeout_ms, rise, fall, params (shallow-merged).",
    )
    enabled = models.BooleanField(default=True)

    apply_to_children = models.BooleanField(
        default=True,
        help_text="Prefix assignments only: also apply to child IPs in the "
        "prefix's containment tree.",
    )
    exclusions = models.ManyToManyField(
        "api.IPAddress",
        blank=True,
        related_name="check_assignment_exclusions",
        help_text="Child IPs to skip for a prefix assignment.",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_check_assignments",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                name="checkassignment_exactly_one_target",
                condition=(
                    models.Q(ip_address__isnull=False, prefix__isnull=True)
                    | models.Q(ip_address__isnull=True, prefix__isnull=False)
                ),
            ),
            models.UniqueConstraint(
                fields=["template", "ip_address"],
                name="uniq_assignment_template_ip",
                condition=models.Q(ip_address__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["template", "prefix"],
                name="uniq_assignment_template_prefix",
                condition=models.Q(prefix__isnull=False),
            ),
        ]
        indexes = [
            models.Index(fields=["tenant"]),
            models.Index(fields=["ip_address"]),
            models.Index(fields=["prefix"]),
        ]

    def __str__(self) -> str:
        target = self.ip_address_id or self.prefix_id
        return f"{self.template_id} → {target}"


class MonitoringProfile(TimestampedModel):
    """Named bundle of check templates used by monitoring policies."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="monitoring_profiles"
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    description = models.TextField(blank=True)
    templates = models.ManyToManyField(
        CheckTemplate, blank=True, related_name="monitoring_profiles"
    )
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_monitoringprofile_tenant_slug"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class MonitoringPolicy(TimestampedModel):
    """Inherited monitoring configuration for global, VRF, type/role, device,
    and prefix scopes. Existing explicit CheckAssignment rows still win."""

    SCOPE_GLOBAL = "global"
    SCOPE_VRF = "vrf"
    SCOPE_DEVICE_TYPE = "device_type"
    SCOPE_DEVICE_ROLE = "device_role"
    SCOPE_DEVICE = "device"
    SCOPE_PREFIX = "prefix"
    SCOPE_SITE = "site"
    SCOPE_REGION = "region"
    SCOPE_PLATFORM = "platform"
    #: From the registry, so a scope cannot exist for the resolver and not for
    #: the form, or the other way round.
    SCOPE_CHOICES = policy_scopes.CHOICES

    # Which of a device's IPs a device/type/role policy applies to. Ignored for
    # global/vrf/prefix scopes (those already target every IP in their scope).
    TARGET_ALL = "all"
    TARGET_INTERFACES = "interfaces"
    TARGET_PRIMARY = "primary"
    TARGET_OOB = "oob"
    TARGET_CHOICES = [
        (TARGET_ALL, "All IPs"),
        (TARGET_INTERFACES, "Interface IPs"),
        (TARGET_PRIMARY, "Primary IP"),
        (TARGET_OOB, "OOB / management IP"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="monitoring_policies"
    )
    scope = models.CharField(max_length=24, choices=SCOPE_CHOICES)
    vrf = models.ForeignKey(
        "api.VRF", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_policies",
    )
    device_type = models.ForeignKey(
        "api.DeviceType", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_policies",
    )
    device_role = models.ForeignKey(
        "api.DeviceRole", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_policies",
    )
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_policies",
    )
    prefix = models.ForeignKey(
        "api.Prefix", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_policies",
    )
    # Every target field is nullable, and has to stay that way: the RBAC
    # visibility filter recognises a global policy by all of them being null.
    #: Named `target_site`, not `site`: a field called `site` is the record's
    #: *owning* site everywhere else in Danbyte, and the site-separation
    #: stamper fills one in for a single-site creator. This is the site the
    #: policy is *about*, which is a different thing - and left unrenamed, a
    #: site-scoped admin's every policy came out stamped and then failed its
    #: own visibility check.
    target_site = models.ForeignKey(
        "api.Site", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_policies",
    )
    region = models.ForeignKey(
        "api.Region", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_policies",
    )
    platform = models.ForeignKey(
        "api.Platform", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_policies",
    )
    enabled = models.BooleanField(default=True)
    inherit = models.BooleanField(default=True)

    # ── filters ────────────────────────────────────────────────────────
    # Filters narrow a scope; they are not scopes themselves. Two reasons.
    # A scope must own a target field the RBAC visibility query can test, and
    # a name pattern has no object to point at - giving it one would break the
    # query that recognises a global policy by every target being null. And a
    # ladder needs an answer to "is a tag more specific than a role", which
    # nobody can predict. As filters they simply AND with the scope's match,
    # which is safe because a policy can only ever *add* checks, never
    # disable one.
    match_tags = models.JSONField(
        default=list, blank=True,
        help_text="Tag slugs the device must carry - all of them. Empty = any.",
    )
    match_name = models.CharField(
        max_length=200, blank=True, default="",
        help_text="Glob the device name must match, e.g. 'core-*'. Empty = any.",
    )
    match_interface = models.CharField(
        max_length=200, blank=True, default="",
        help_text=(
            "Glob the address's interface name must match, e.g. 'Gi0/0/*'. "
            "Empty = any. An address bound to no interface never matches."
        ),
    )
    match_hardware = models.CharField(
        max_length=200, blank=True, default="",
        help_text=(
            "Glob at least one of the device's inventory items or installed "
            "modules must match, by name or part number, e.g. '*PSU*'. "
            "Empty = any."
        ),
    )

    target = models.CharField(
        max_length=16,
        choices=TARGET_CHOICES,
        default=TARGET_ALL,
        help_text="For device/type/role scopes: which of the device's IPs the "
        "policy's checks run against. Ignored for global/vrf/prefix scopes.",
    )
    interval_seconds = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Per-scope check frequency override, in seconds. Null = use "
        "the tenant's global default interval. The most-specific policy that "
        "sets it wins (a prefix beats the VRF beats global).",
    )
    profiles = models.ManyToManyField(
        MonitoringProfile, blank=True, related_name="policies"
    )
    templates = models.ManyToManyField(
        CheckTemplate, blank=True, related_name="monitoring_policies"
    )

    class Meta:
        ordering = ["scope", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "scope", "vrf"],
                name="uniq_monitoringpolicy_vrf",
                condition=models.Q(vrf__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["tenant", "scope", "device_type"],
                name="uniq_monitoringpolicy_device_type",
                condition=models.Q(device_type__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["tenant", "scope", "device_role"],
                name="uniq_monitoringpolicy_device_role",
                condition=models.Q(device_role__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["tenant", "scope", "device"],
                name="uniq_monitoringpolicy_device",
                condition=models.Q(device__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["tenant", "scope", "prefix"],
                name="uniq_monitoringpolicy_prefix",
                condition=models.Q(prefix__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["tenant", "scope", "target_site"],
                name="uniq_monitoringpolicy_site",
                condition=models.Q(target_site__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["tenant", "scope", "region"],
                name="uniq_monitoringpolicy_region",
                condition=models.Q(region__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["tenant", "scope", "platform"],
                name="uniq_monitoringpolicy_platform",
                condition=models.Q(platform__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.scope} policy"


class PrefixSweep(models.Model):
    """The last discovery sweep of a prefix (``monitoring.sweeps``): when, how
    long, and what it found. Derived from the network and written by the sweep
    alone: never edited, not in the change log."""

    prefix = models.OneToOneField(
        "api.Prefix", on_delete=models.CASCADE, primary_key=True, related_name="+")
    #: One sweep; a second one that starts meanwhile takes the row over.
    run = models.UUIDField(default=uuid.uuid4)
    #: Null when none has started yet.
    started_at = models.DateTimeField(null=True, blank=True)
    #: *Discover now* was pressed and the prefix's Outpost doesn't know yet.
    requested_at = models.DateTimeField(null=True, blank=True)
    #: Null while it runs.
    finished_at = models.DateTimeField(null=True, blank=True)
    #: A large prefix is swept by several jobs: how many are still to report.
    parts_left = models.PositiveIntegerField(default=1)
    hosts = models.PositiveIntegerField(default=0)
    responders = models.PositiveIntegerField(default=0)
    #: Addresses that were not in Danbyte yet.
    created = models.PositiveIntegerField(default=0)
    #: Addresses that answered the sweep before this one and not this one.
    gone = models.PositiveIntegerField(default=0)
    #: Who answered: one bit per address, counted from the network address of
    #: ``cidr``. Of another network it says nothing.
    cidr = models.CharField(max_length=64, blank=True, default="")
    answered = models.BinaryField(default=bytes, blank=True)

    def __str__(self) -> str:
        return f"{self.cidr} @ {self.started_at}"


class MonitoringDenySubnet(TimestampedModel):
    """VRF-scoped CIDR block excluded from monitoring policy materialisation and
    discovery surfaces."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="monitoring_deny_subnets"
    )
    vrf = models.ForeignKey(
        "api.VRF", on_delete=models.CASCADE, null=True, blank=True,
        related_name="monitoring_deny_subnets",
    )
    cidr = models.CharField(max_length=64)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["cidr"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "vrf", "cidr"], name="uniq_monitoringdeny_vrf_cidr"
            ),
        ]

    def clean(self):

        ipaddress.ip_network(self.cidr, strict=False)

    def __str__(self) -> str:
        return self.cidr

    @property
    def target_kind(self) -> str:
        return "ip" if self.ip_address_id else "prefix"


# ─── Time-series + roll-up ────────────────────────────────────────────────


class CheckResult(models.Model):
    """One executed check attempt - append-only time-series.

    High write volume: indexed on ``(target_ip, timestamp)`` for the per-target
    history queries and sparklines. A native PostgreSQL RANGE partition by
    ``timestamp`` (monthly) is the planned scaling step; the retention/pruning
    job (milestone 5) deletes or downsamples old rows.
    """

    id = models.BigAutoField(primary_key=True)
    # db_index=False on tenant/target_ip: both are covered as prefixes of the
    # composite Meta indexes below - the auto FK btrees were pure write
    # amplification on a ~600k-inserts/day table and were never scanned.
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        related_name="check_results",
        db_index=False,
    )
    target_ip = models.ForeignKey(
        "api.IPAddress",
        on_delete=models.CASCADE,
        related_name="check_results",
        db_index=False,
    )
    template = models.ForeignKey(
        CheckTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="results",
    )
    assignment = models.ForeignKey(
        CheckAssignment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="results",
    )
    kind = models.CharField(max_length=32, choices=CheckKind.choices)

    timestamp = models.DateTimeField(default=timezone.now, db_index=True)
    status = models.CharField(max_length=8, choices=CheckStatus.choices)
    latency_ms = models.FloatField(null=True, blank=True)
    detail = models.JSONField(
        default=dict,
        blank=True,
        help_text="Protocol-specific payload (rtt, snmp oid/value, http code, "
        "banner, error string).",
    )
    #: Which engine actually ran this - an Outpost, the Zabbix driver - or
    #: null for the core's own workers. Stamped from the ingest call, not
    #: copied from the state's binding: a ping on a Zabbix-bound device is run
    #: locally, and the binding would say Zabbix. No index on purpose: this is
    #: displayed on a row that was already found, never used to find one.
    engine = models.ForeignKey(
        "MonitoringEngine", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+", db_index=False,
    )

    class Meta:
        ordering = ["-timestamp"]
        # Deliberately minimal for a high-write table (issue #155):
        # (target_ip, -timestamp) serves the history endpoint directly and the
        # sparkline query via its prefix (template is a cheap post-filter over
        # the handful of interleaved templates per IP); (tenant, -timestamp)
        # serves the dashboard hourly buckets and the tenant-cascade delete.
        # The former (target_ip, template, -timestamp) index cost 1GB at 10M
        # rows and had never been scanned.
        indexes = [
            models.Index(fields=["target_ip", "-timestamp"]),
            models.Index(fields=["tenant", "-timestamp"]),
        ]

    def __str__(self) -> str:
        return f"{self.target_ip_id} {self.kind} {self.status} @ {self.timestamp:%Y-%m-%d %H:%M}"


class CheckState(TimestampedModel):
    """Current rolled-up status for one (target IP, template) pair.

    Denormalised so sortable status columns and detail badges never scan the
    history table. Also carries the scheduler bookkeeping (``next_run`` /
    ``in_flight``) used by the dispatcher to pick due checks without re-walking
    the prefix tree every tick.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="check_states"
    )
    target_ip = models.ForeignKey(
        "api.IPAddress", on_delete=models.CASCADE, related_name="check_states"
    )
    template = models.ForeignKey(
        CheckTemplate, on_delete=models.CASCADE, related_name="states"
    )
    assignment = models.ForeignKey(
        CheckAssignment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="states",
        help_text="The assignment that produced this effective check (may be "
        "inherited from a prefix).",
    )
    engine = models.ForeignKey(
        "MonitoringEngine",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="check_states",
        help_text="Which engine runs this check - resolved from the target's "
        "site/location at materialise time (null = the tenant's local engine).",
    )
    #: Since when this engine runs it; null: always. What another engine missed
    #: before that is not its (:mod:`monitoring.gaps`).
    engine_since = models.DateTimeField(null=True, blank=True)
    kind = models.CharField(max_length=32, choices=CheckKind.choices)

    interval_seconds = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Resolved per-target frequency override for policy-sourced "
        "checks (from the most-specific MonitoringPolicy that sets one). Null "
        "= use the tenant's global default. Assignment-sourced checks ignore "
        "this and follow their own schedule.",
    )
    #: Resolved fast-lane interval (template or assignment override); null =
    #: the minute beat. ``fast_owned`` is set by the lane when it takes the
    #: state within the tenant's cap; a fast state nobody owns, or one whose
    #: lane has stopped answering, runs on the beat at interval_seconds.
    interval_ms = models.PositiveIntegerField(null=True, blank=True)
    fast_owned = models.BooleanField(default=False)
    #: The downsampling clock: when the lane last wrote an aggregated result.
    last_recorded_at = models.DateTimeField(null=True, blank=True)
    #: The open recording window's running totals, for checks an Outpost
    #: reports in batches - the aggregate must cover the whole window, not
    #: the last batch.
    fast_window = models.JSONField(default=dict, blank=True)

    status = models.CharField(
        max_length=8, choices=CheckStatus.choices, default=CheckStatus.UNKNOWN
    )
    since = models.DateTimeField(
        null=True, blank=True, help_text="When the current status began."
    )
    last_checked = models.DateTimeField(null=True, blank=True)
    last_latency_ms = models.FloatField(null=True, blank=True)
    last_detail = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "The latest result's protocol payload, denormalised. A list page "
            "wanting the open-problem count or which protocols an external "
            "system can reach a host on must not scan the history table for "
            "it - the same reason status and latency live here."
        ),
    )
    consecutive_success = models.PositiveIntegerField(default=0)
    consecutive_fail = models.PositiveIntegerField(default=0)

    next_run = models.DateTimeField(
        null=True, blank=True, db_index=True, help_text="Dispatcher: due when <= now."
    )
    in_flight = models.BooleanField(
        default=False, help_text="Dispatcher: a run is currently enqueued/executing."
    )
    in_flight_since = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the current run was claimed. Lets the reaper reclaim "
        "states orphaned by a dead/restarted worker.",
    )

    # ─── flapping, as a state ─────────────────────────────────────────────
    # Set by the flap sweep when bad transitions in the flap window reach the
    # threshold; sticky until an operator confirms the host is fine, or - if
    # the tenant asks for it - until it has been quiet for the settle time.
    # ``Alert.flapping`` mirrors this; the "flapping a lot" list reads it.
    flapping_since = models.DateTimeField(null=True, blank=True)
    flap_count = models.PositiveIntegerField(default=0)
    #: When somebody last said "not flapping" - only bad transitions after
    #: this count towards flagging it again, so a confirmation means
    #: something and the flag re-arms only on new evidence.
    flap_cleared_at = models.DateTimeField(null=True, blank=True)
    flap_cleared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["target_ip", "kind"]
        constraints = [
            models.UniqueConstraint(
                fields=["target_ip", "template"], name="uniq_checkstate_target_template"
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["next_run", "in_flight"]),
            models.Index(fields=["tenant", "flapping_since"]),
        ]

    @property
    def flapping(self) -> bool:
        return self.flapping_since is not None

    def __str__(self) -> str:
        return f"{self.target_ip_id} {self.kind} = {self.status}"


class MonitoringSettings(SettingsRow):
    """Per-tenant monitoring defaults and policy.

    One row per tenant (``for_tenant`` get-or-creates it). Holds the global
    schedule switch, the default interval new checks inherit, the **stale**
    thresholds (how long an IP stays down before it's flagged chronic), and the
    **skip** policy (IPs whose status is in ``skip_ip_statuses`` are not checked
    - e.g. *reserved* addresses).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, related_name="monitoring_settings"
    )

    global_enabled = models.BooleanField(
        default=True,
        help_text="Master switch that 'follow global' assignments obey.",
    )
    default_interval_seconds = models.PositiveIntegerField(
        default=300, help_text="Interval new checks inherit by default."
    )

    stale_after_scans = models.PositiveSmallIntegerField(
        default=10,
        help_text="Consecutive failed checks before a down IP is marked stale "
        "(0 = never by scan count).",
    )
    stale_after_days = models.PositiveSmallIntegerField(
        default=0,
        help_text="Days continuously down before a down IP is marked stale "
        "(0 = never by time).",
    )

    skip_ip_statuses = models.ManyToManyField(
        "api.Status",
        blank=True,
        related_name="monitoring_skip_settings",
        help_text="IPs whose status is one of these are skipped (not checked).",
    )

    # Reverse-DNS enrichment: resolve each monitored IP's PTR and write it to
    # IPAddress.dns_name.
    # Firmware on stackable switches pre-allocates ports for members that
    # aren't there (an Aruba 1960 reports 200+ of them). SNMP flags those
    # notPresent; importing them as normal enabled ports buries the real
    # ones (#97).
    snmp_import_not_present = models.BooleanField(
        default=False,
        help_text="Import interfaces the agent reports as notPresent "
        "(pre-allocated stack ports). Off = skip them on sync and drift.",
    )

    # ─── SNMP → source-of-truth policy (all opt-in; defaults keep the
    #     shipped behaviour) ────────────────────────────────────────────
    snmp_update_only = models.BooleanField(
        default=False,
        help_text="SNMP never ADDS interfaces - drift and sync only update "
        "fields on ports that already exist.",
    )
    snmp_skip_unrouted_vlans = models.BooleanField(
        default=False,
        help_text="Skip L2 VLAN pseudo-interfaces (Cisco's 'unrouted VLAN N' "
        "ifTable rows) - they are VLANs, not ports. Routed SVIs stay.",
    )
    snmp_mac_from_fdb = models.BooleanField(
        default=False,
        help_text="Interface MAC drift/sync uses the MAC-table entry learned "
        "on the port (the attached device) instead of the port's own hardware "
        "MAC. Ports with several learned MACs are left alone.",
    )
    snmp_default_vrf = models.ForeignKey(
        "api.VRF", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="VRF that SNMP-discovered addresses land in when neither "
        "the interface nor a device/role/type/site binding names one.",
    )

    dns_sync_enabled = models.BooleanField(
        default=False,
        help_text="Resolve reverse DNS (PTR) for monitored IPs and store it as "
        "the IP's dns_name.",
    )
    dns_clear_on_missing = models.BooleanField(
        default=False,
        help_text="Clear dns_name when the PTR lookup returns nothing.",
    )
    dns_preserve_if_alive = models.BooleanField(
        default=True,
        help_text="Keep the existing dns_name on a failed lookup if the IP is "
        "currently up (transient DNS blip vs. a real removal).",
    )
    dns_resolvers = models.JSONField(
        default=list,
        blank=True,
        help_text="Nameservers to ask for PTR lookups, as IP addresses, tried "
        "in order. These are queried directly - the Danbyte host does not need "
        "DNS configured for this. Empty means use the host's own resolver.",
    )

    # ─── alerting policy (A5) ────────────────────────────────────────────
    # Re-page still-firing alerts that nobody has acked/silenced/resolved.
    renotify_enabled = models.BooleanField(
        default=False,
        help_text="Re-send a reminder for alerts still firing and unacknowledged.",
    )
    renotify_interval_minutes = models.PositiveIntegerField(
        default=60, help_text="Minutes between renotifications of a firing alert."
    )
    # Escalate an alert left firing + unacked too long (bumps it to critical).
    escalate_enabled = models.BooleanField(default=False)
    escalate_after_minutes = models.PositiveIntegerField(
        default=120,
        help_text="Minutes a firing, unacked alert waits before escalating to critical.",
    )
    # Flap dampening: an alert whose condition opens repeatedly in a short window
    # is marked flapping and excluded from renotify until it settles.
    flap_threshold = models.PositiveSmallIntegerField(
        default=5,
        help_text="Opens within the flap window before an alert is marked flapping "
        "(0 = disable flap detection).",
    )
    flap_window_minutes = models.PositiveIntegerField(
        default=30, help_text="Window for counting flaps."
    )
    # Off: a flapping state stays until somebody confirms the host is fine,
    # because "it stopped bouncing" and "it is fine" are different claims and
    # the second is the operator's to make. On: it clears itself once the
    # check has been quiet for the settle time.
    auto_clear_flapping = models.BooleanField(
        default=False,
        help_text="Clear a flapping state on its own once the check has been quiet "
        "for the settle time. Off keeps it until an operator confirms.",
    )
    auto_clear_flapping_after_minutes = models.PositiveIntegerField(
        default=30, help_text="Quiet minutes before a flapping state clears itself."
    )
    # ─── the fast lane ────────────────────────────────────────────────────
    # A ceiling on sub-minute checks, because a thousand one-second pings is
    # a decision somebody should make on purpose. Checks over the cap run on
    # the minute beat at their fallback interval. 0 turns the lane off.
    fast_lane_max_checks = models.PositiveIntegerField(
        default=500,
        help_text="How many sub-minute checks the fast lane runs for this tenant "
        "(0 = none; the rest run at their fallback interval).",
    )
    # ── Latency spikes (rollups) ──────────────────────────────────────────
    #: A probe is a spike when it is slower than max(factor × the check's own
    #: 7-day median, median + floor). Per check, never against the estate: an
    #: SSH login is slow next to a ping and that is not a spike.
    spike_factor = models.FloatField(
        default=3.0,
        db_default=3.0,
        help_text="A probe slower than this many times its check's 7-day "
        "median latency counts as a spike.",
    )
    #: Per kind, the least a probe must exceed its median by before it can be
    #: a spike - so a 1 ms ping going to 3 ms is not news. {"icmp": 5, ...};
    #: kinds left out use the built-in floors in monitoring.rollups.
    spike_floor_ms = models.JSONField(default=dict, blank=True, db_default=models.Value({}, models.JSONField()))
    #: The window list pages' Availability column covers unless a viewer
    #: picks another: 24h, 7d, 30d, 90d, or month/quarter/year to date.
    availability_frame = models.CharField(
        max_length=4, default="30d", db_default="30d",
        choices=[("24h", "24 hours"), ("7d", "7 days"), ("30d", "30 days"),
                 ("90d", "90 days"), ("mtd", "Month to date"),
                 ("qtd", "Quarter to date"), ("ytd", "Year to date")],
    )
    # Grouping: when one batch opens many alerts (e.g. a switch dies), send one
    # digest per channel instead of a storm of individual messages.
    group_notifications = models.BooleanField(
        default=True,
        help_text="Coalesce a burst of new alerts into one grouped notification.",
    )
    group_threshold = models.PositiveSmallIntegerField(
        default=3,
        help_text="New alerts in one scan batch before they're grouped into a digest.",
    )

    # ─── root-cause alerting (#450) ──────────────────────────────────────
    # Inert until the tenant records device dependencies. db_default so a
    # rolling upgrade's old code can still insert a settings row.
    ROOT_CAUSE_SMART = "smart"
    ROOT_CAUSE_ALWAYS = "always"
    root_cause_enabled = models.BooleanField(
        default=True, db_default=True,
        help_text="Alerts of a device whose upstream is down are explained by "
        "it, and one root-cause message goes out instead.",
    )
    root_cause_hold_seconds = models.PositiveIntegerField(
        default=60, db_default=60,
        validators=[MinValueValidator(0), MaxValueValidator(600)],
        help_text="How long an alert of a device with upstreams waits for its "
        "upstreams' checks before it is sent.",
    )
    root_cause_hold_mode = models.CharField(
        max_length=8, default=ROOT_CAUSE_SMART, db_default=ROOT_CAUSE_SMART,
        choices=[(ROOT_CAUSE_SMART, "While an upstream is unconfirmed"),
                 (ROOT_CAUSE_ALWAYS, "Always")],
        help_text="smart holds only while an upstream is failing or not "
        "recently confirmed up; always holds every such alert.",
    )

    # ─── certificate expiry alerting (X2) ────────────────────────────────
    # Thresholds for the expiry alerts raised over certificate *bindings*
    # (endpoints), not certificate rows - see ``monitoring.cert_expiry``.
    # A tenant with no settings row still alerts, on the defaults below.
    cert_expiry_alerts_enabled = models.BooleanField(
        default=True,
        help_text="Raise alerts for endpoints serving a certificate that is "
        "close to expiry or already expired.",
    )
    cert_expiry_warning_days = models.PositiveSmallIntegerField(
        default=30,
        help_text="Days before expiry a warning alert opens. Must be above your "
        "certificates' renewal lead time, or a freshly renewed short-lived "
        "certificate re-opens the alert immediately.",
    )
    cert_expiry_critical_days = models.PositiveSmallIntegerField(
        default=7,
        help_text="Days before expiry the alert becomes critical. An already "
        "expired certificate is a separate, worse state again.",
    )
    cert_binding_stale_days = models.PositiveSmallIntegerField(
        default=7,
        help_text="Days without observing an endpoint before its binding counts "
        "as stale. A stale binding stops alerting - nobody is served by a "
        "certificate we can no longer see - but is never deleted.",
    )

    # ─── discovery (M12) ─────────────────────────────────────────────────
    # Opt-in subnet discovery: periodically ICMP-sweep prefixes flagged
    # ``auto_discover`` and create IPs for responders not yet recorded.
    discovery_enabled = models.BooleanField(
        default=False,
        help_text="Master switch for periodic subnet discovery (per-prefix opt-in).",
    )
    discovery_min_prefix_length = models.PositiveSmallIntegerField(
        default=22,
        help_text="Smallest prefix length (largest subnet) discovery will sweep. "
        "22 = up to /22 (~1k hosts); guards against scanning huge ranges.",
    )
    discovery_interval_minutes = models.PositiveIntegerField(
        default=30,
        help_text="How often each auto-discover prefix is re-swept, in minutes.",
    )
    discovery_all_prefixes = models.BooleanField(
        default=False,
        help_text="Auto-discover every prefix by default (no per-prefix opt-in "
        "needed). Per-prefix auto_discover still enrols a subnet + its children.",
    )

    # ─── stale auto-cleanup (M13) ────────────────────────────────────────
    # Opt-in: delete *discovered* IPs that have been unreachable for longer
    # than the threshold. Never touches user-created IPs.
    cleanup_enabled = models.BooleanField(
        default=False,
        help_text="Delete discovered IPs unreachable for longer than the grace period.",
    )
    cleanup_after_days = models.PositiveSmallIntegerField(
        default=30,
        help_text="Days a discovered IP must be unseen before cleanup removes it.",
    )

    # ─── switch-link suggestions (issue #22, multiple sources #39) ───────
    # On pure-L2 networks each switch's own ARP table only knows its
    # management peers; the useful IP↔MAC truth lives on the gateway - or on
    # SEVERAL gateways, when more than one firewall routes for the tenant.
    # Their tables are merged (union, first answer per MAC wins in device-name
    # order) and feed every switch's port suggestions.
    arp_source_devices = models.ManyToManyField(
        "api.Device",
        blank=True,
        related_name="+",
        help_text="Merge these devices' ARP tables (e.g. the gateway "
        "firewalls) for switch-link suggestions instead of each switch's own.",
    )

    # ─── MAC tracking (#284) ─────────────────────────────────────────────
    # db_default on each so a rolling upgrade's old code can still insert a
    # settings row while the new columns exist.
    mac_port_display_limit = models.PositiveSmallIntegerField(
        default=4, db_default=4,
        validators=[MinValueValidator(0), MaxValueValidator(64)],
        help_text="Learned MACs listed per port before '+N more'. 0 = all.",
    )
    mac_uplink_threshold = models.PositiveIntegerField(
        default=4, db_default=4,
        validators=[MinValueValidator(0), MaxValueValidator(4096)],
        help_text="A port that learns more distinct MACs than this counts as "
        "an uplink. 0 turns the count rule off.",
    )
    mac_uplink_lldp = models.BooleanField(
        default=True, db_default=True,
        help_text="A port whose LLDP neighbour is a switch counts as an uplink.",
    )
    mac_retention_days = models.PositiveSmallIntegerField(
        default=30, db_default=30,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="Learned MACs and ARP entries unseen for longer than this "
        "are forgotten.",
    )
    #: Scheduled SNMP polling from the core (#284 P4b): how often each
    #: local-engine device is polled by ``dispatch_snmp_polls``. 0 = off, the
    #: default on fresh installs and upgrades alike.
    SNMP_POLL_INTERVALS = (0, 15, 30, 60)
    snmp_poll_interval_minutes = models.PositiveSmallIntegerField(
        default=0, db_default=0,
        choices=[(0, "Off"), (15, "15 minutes"), (30, "30 minutes"), (60, "1 hour")],
        help_text="Poll every device the core polls this often. 0 = off.",
    )

    # ─── flapping monitor (M22) ──────────────────────────────────────────
    # IPs with one of these statuses are excluded from the "flapping a lot"
    # surface - e.g. a DHCP-scope status where churn is expected and noisy.
    flap_exclude_ip_statuses = models.ManyToManyField(
        "api.Status",
        blank=True,
        related_name="monitoring_flap_exclude_settings",
        help_text="IPs with these statuses are never flagged as flapping "
        "(e.g. DHCP scopes).",
    )

    # ─── distributed engines ─────────────────────────────────────────────
    # Tenant-wide default engine - used when a target's site/location doesn't
    # pin one. Null falls back to the tenant's built-in local engine.
    # Minutes without contact before a remote engine is flagged offline and
    # the channels are notified (#129). 0 = automatic: 3x its poll interval,
    # minimum 3 minutes.
    engine_offline_after_minutes = models.PositiveIntegerField(default=0)
    default_engine = models.ForeignKey(
        "MonitoringEngine",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="default_for_settings",
        help_text="Default monitoring engine for targets with no site/location "
        "engine assigned (null = the local built-in engine).",
    )
    # The Outpost agent's git repo - set once, then pick versions from a dropdown
    # in the package store (Danbyte fetches the CI-built binary of a release).
    outpost_repo_url = models.CharField(
        max_length=512, blank=True,
        help_text="GitHub repo of the Outpost agent, e.g. "
        "https://github.com/danbyte-net/danbyte-outpost.",
    )
    outpost_repo_token = EncryptedJSONField(
        objects=True,
        help_text="Optional GitHub token for a private Outpost repo; {} if none.",
    )

    class Meta:
        verbose_name = "Monitoring settings"
        verbose_name_plural = "Monitoring settings"

    def __str__(self) -> str:
        return f"Monitoring settings for {self.tenant_id}"

    @classmethod
    def for_tenant(cls, tenant) -> "MonitoringSettings":
        from core import looking

        if looking.active():  # a read that must not write
            return cls.objects.filter(tenant=tenant).first() or cls(tenant=tenant)
        obj, _ = cls.objects.get_or_create(tenant=tenant)
        return obj


class MonitoringEngine(TimestampedModel):
    """Where checks for a scope actually run.

    * ``local`` - the core server's RQ workers. One built-in, un-deletable row
      per tenant (``local_for``). Unassigned targets resolve here, so nothing
      changes for deployments that never install an Outpost.
    * ``remote`` - a **Danbyte Outpost**: an agent installed at a site that has
      no direct path to the core. It runs the same check code as the core and
      exchanges work/results over one of two **transports** (per engine):

        - ``pull`` - the Outpost dials **out** to Danbyte over HTTPS (443) and
          pulls work / pushes results, authenticating with ``token``. For NAT'd
          sites that can reach out but can't be reached in.
        - ``ssh`` - Danbyte dials **out** to the Outpost over SSH (22) and drives
          it, for locked-down sites where only ``Danbyte → host`` is permitted.
          (SSH connection fields + driver land in Phase 1.)

    Assigned to a Site/Location (their ``monitoring_engine`` FK) or set as the
    tenant default (``MonitoringSettings.default_engine``); resolution order lives
    in ``monitoring/engines.py``.
    """

    LOCAL = "local"
    REMOTE = "remote"
    KIND_CHOICES = [(LOCAL, "Local (built-in)"), (REMOTE, "Outpost")]

    PULL = "pull"
    SSH = "ssh"
    TRANSPORT_CHOICES = [
        (PULL, "Outpost dials out (HTTPS 443)"),
        (SSH, "Danbyte dials in (SSH 22)"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="monitoring_engines"
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    # How the core and this Outpost exchange work/results (see class docstring).
    transport = models.CharField(
        max_length=8, choices=TRANSPORT_CHOICES, default=PULL
    )
    description = models.TextField(blank=True)
    # No fixed choices, and wide enough for a real name: a driver-registered
    # kind ("zabbix", "prometheus", "checkmk") is as valid here as the two
    # built-ins, and is validated against monitoring.engine_drivers' registry
    # rather than an enum - the same shape DeploymentSettings.secrets_provider
    # uses for pluggable secret stores.
    kind = models.CharField(max_length=32, default=REMOTE)
    enabled = models.BooleanField(default=True)
    # Bearer secret the Outpost authenticates with, stored as {"secret": …}.
    # Write-only - the API exposes only whether it's set, never the value.
    token = EncryptedJSONField(
        help_text="Outpost auth token (remote engines); {} until enrolled."
    )
    poll_interval_seconds = models.PositiveIntegerField(
        default=15, help_text="How often the Outpost polls the core for work."
    )
    #: The agent said it runs a fast lane of its own (hello ``fast: true``).
    #: Until it does, its sub-minute checks are handed out on the minute beat
    #: like everything else - an older agent must keep working unchanged.
    agent_fast = models.BooleanField(default=False)
    #: What the agent says it can do beyond checks, from its last hello:
    #: ``{"discovery": {"kinds": [...], "nmap": {"version": ...} | None,
    #: "nmap_reason": ...}, "runtime": {"root": bool}}``. ``{}`` for an agent
    #: that predates it, which is then handed no such work. ``runtime`` (0.10+,
    #: also from an SSH ``once``) only drives a warning; absent = unknown.
    agent_capabilities = models.JSONField(default=dict, blank=True, db_default={})
    # When on, the agent self-updates to the default ("golden") release whenever
    # its version differs - pull-transport binary Outposts only.
    auto_update = models.BooleanField(default=False)
    # Set by the "Discover now" button so this Outpost sweeps its due prefixes on
    # its *next* poll instead of waiting for the periodic cycle; cleared when it
    # pulls sweep-work.
    sweep_requested_at = models.DateTimeField(null=True, blank=True)
    #: When it last asked for prefixes to sweep, or reported them: it asks
    #: again SWEEP_INTERVAL_SECONDS later (monitoring.outpost_views).
    sweep_polled_at = models.DateTimeField(null=True, blank=True)
    # Set by a device's "Poll now" when this engine owns it (#128), so the
    # Outpost runs its SNMP discovery cycle on the next poll instead of
    # waiting for the periodic one; cleared when it pulls snmp-work.
    snmp_requested_at = models.DateTimeField(null=True, blank=True)
    # SSH-transport connection - how Danbyte dials *in* to the Outpost host.
    ssh_host = models.CharField(max_length=255, blank=True)
    ssh_port = models.PositiveIntegerField(default=22)
    ssh_user = models.CharField(max_length=64, blank=True)
    # Encrypted at rest, never serialised out. {"private_key": …} or
    # {"password": …} - how Danbyte authenticates to the host.
    ssh_credential = EncryptedJSONField(
        objects=True,
        help_text="SSH key/password for the SSH transport; {} until set."
    )
    # The host's expected public key ("ssh-ed25519 AAAA…"), pinned so Danbyte
    # verifies the server it connects to. Blank = trust-on-first-use (a warning
    # is logged). Not secret - it's the host's public key.
    ssh_host_key = models.TextField(blank=True)
    # Heartbeat / agent facts - updated each time the Outpost checks in.
    last_seen_at = models.DateTimeField(null=True, blank=True)
    # Set by the dispatcher's health sweep when a remote engine with assigned
    # checks goes unreachable (no poll within ~3× its interval); cleared on
    # recovery. Null = healthy. Drives the UI banner + channel notifications.
    stale_since = models.DateTimeField(null=True, blank=True)
    agent_version = models.CharField(max_length=40, blank=True)
    agent_hostname = models.CharField(max_length=255, blank=True)
    agent_ip = models.CharField(max_length=45, blank=True)
    # Reverse DNS. PTR is the one lookup whose right answer depends on where it
    # is asked from, so an Outpost can run it locally instead of the core.
    dns_resolve_locally = models.BooleanField(
        default=False,
        help_text="Let this Outpost resolve PTR records itself, instead of the "
        "Danbyte server doing it. Use when the Outpost can see DNS the server "
        "cannot.",
    )
    dns_resolvers = models.JSONField(
        default=list,
        blank=True,
        help_text="Nameservers this Outpost asks, as IP addresses, tried in "
        "order. Empty means the Outpost's own host resolver.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"],
                name="uniq_monitoringengine_tenant_slug",
            ),
            # Exactly one built-in local engine per tenant.
            models.UniqueConstraint(
                fields=["tenant"],
                condition=models.Q(kind="local"),
                name="uniq_local_engine_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"

    @property
    def is_local(self) -> bool:
        return self.kind == self.LOCAL

    @property
    def token_set(self) -> bool:
        return bool((self.token or {}).get("secret"))

    @property
    def ssh_configured(self) -> bool:
        cred = self.ssh_credential or {}
        return bool(self.ssh_host and self.ssh_user and (cred.get("private_key") or cred.get("password")))

    @classmethod
    def local_for(cls, tenant) -> "MonitoringEngine":
        """The tenant's built-in local engine - created on first access."""
        from core import looking

        if looking.active():  # a read that must not write
            return cls.objects.filter(tenant=tenant, kind=cls.LOCAL).first() or cls(
                tenant=tenant, kind=cls.LOCAL, name="Local (built-in)", slug="local")
        obj, _ = cls.objects.get_or_create(
            tenant=tenant,
            kind=cls.LOCAL,
            defaults={"name": "Local (built-in)", "slug": "local"},
        )
        return obj


class MonitoringGap(models.Model):
    """Time in which an engine, or Danbyte's own scheduler, could not look. The
    checks it runs are not measured then (:mod:`monitoring.gaps`)."""

    SERVER, ENGINE = "server", "engine"
    KIND_CHOICES = [(SERVER, "The Danbyte server"), (ENGINE, "An engine")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=6, choices=KIND_CHOICES)
    #: Null: the scheduler, which looks for every tenant.
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, null=True, blank=True, related_name="monitoring_gaps")
    engine = models.ForeignKey(
        MonitoringEngine, on_delete=models.SET_NULL, null=True, blank=True, related_name="gaps")
    #: The engine's name as it was.
    name = models.CharField(max_length=100, blank=True, default="")
    starts_at = models.DateTimeField()
    #: Null while it lasts.
    ends_at = models.DateTimeField(null=True, blank=True)
    #: Marked by an administrator, with a reason.
    by_hand = models.BooleanField(default=False)
    reason = models.CharField(max_length=300, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    #: For checks that went to another engine since: these, instead of what the
    #: engine runs now.
    states = ArrayField(models.UUIDField(), null=True, blank=True)
    #: ``{check: from when it was measured after all}``, for probes an Outpost
    #: kept and reported later.
    answered = models.JSONField(default=dict, blank=True)
    #: The fast lane stood still as well.
    lane_too = models.BooleanField(default=False)
    #: Whether the stored figures have it, and how far they got.
    rolled = models.BooleanField(default=False)
    rolled_to = models.DateTimeField(null=True, blank=True)
    #: Taken back; the row goes once the stored figures are written again.
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-starts_at"]
        indexes = [
            models.Index(fields=["tenant", "ends_at"], name="monitoringgap_tenant_end"),
            models.Index(fields=["starts_at"], name="monitoringgap_pending",
                         condition=models.Q(rolled=False)),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["engine"], name="uniq_open_gap_per_engine",
                condition=models.Q(ends_at__isnull=True, by_hand=False, states__isnull=True)),
        ]

    def __str__(self) -> str:
        return f"{self.name or 'Danbyte'} {self.starts_at:%Y-%m-%d %H:%M}"

    @property
    def why(self) -> str:
        """What a page says under *Not measured*."""
        if self.by_hand:
            return self.reason or "Marked by an administrator"
        if self.kind == self.SERVER:
            return "The scheduler on the Danbyte server was stopped"
        return f"{self.name} was not connected"


class MonitoringEngineBinding(TimestampedModel):
    """Assigns a monitoring engine to a Device, Site, Location or Prefix.

    Kept on the monitoring side (referencing api ids by ``object_id``) so the
    ``api`` app never depends on ``monitoring`` - the same pattern as
    ``SnmpProfileBinding``. One engine per (tenant, scope, object), resolved
    most-specific-first in ``monitoring/engines.py``: **device → location (→
    parents) → prefix → site → tenant default → local**.

    The device scope is what lets one host answer somewhere else without
    moving its whole site - "this switch is watched by Zabbix, the rest of the
    building is ours" is a normal thing to want, and the site-level switch made
    it an all-or-nothing choice.
    """

    SCOPE_DEVICE = "device"
    SCOPE_SITE = "site"
    SCOPE_LOCATION = "location"
    SCOPE_PREFIX = "prefix"
    SCOPE_CHOICES = [
        (SCOPE_DEVICE, "Device"),
        (SCOPE_SITE, "Site"),
        (SCOPE_LOCATION, "Location"),
        (SCOPE_PREFIX, "Prefix"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="engine_bindings"
    )
    engine = models.ForeignKey(
        MonitoringEngine, on_delete=models.CASCADE, related_name="bindings"
    )
    scope = models.CharField(max_length=16, choices=SCOPE_CHOICES)
    object_id = models.UUIDField(
        help_text="id of the device / site / location / prefix."
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "scope", "object_id"],
                name="uniq_enginebinding_scope_object",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "scope", "object_id"])]

    def __str__(self) -> str:
        return f"{self.engine.name} → {self.scope}:{self.object_id}"


class OutpostRelease(TimestampedModel):
    """A named Outpost build the Danbyte instance stores + serves.

    Deployment-wide (not tenant-scoped) - it's software, not tenant data, and is
    managed by deployment admins. Two sources:

    * ``file`` - an uploaded build (binary / tarball) served straight from
      Danbyte, so **airgapped** hosts that can only reach Danbyte can still
      install it.
    * ``git`` - a git URL + ref; the generated installer does a source install
      (``pip install git+url@ref``), for hosts with internet access.

    An Outpost is installed with the one-liner Danbyte generates for a chosen
    version (``/outpost/install.sh?v=…``), so versions can be pinned per site and
    rolled out centrally.
    """

    FILE = "file"
    GIT = "git"
    SOURCE_CHOICES = [(FILE, "Uploaded file"), (GIT, "Git repository")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.CharField(max_length=64, unique=True)
    source = models.CharField(max_length=4, choices=SOURCE_CHOICES, default=FILE)
    artifact = models.FileField(upload_to="outpost-releases/", blank=True)
    git_url = models.CharField(max_length=512, blank=True)
    git_ref = models.CharField(max_length=128, blank=True)
    description = models.TextField(blank=True)
    is_default = models.BooleanField(default=False)
    size_bytes = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Outpost {self.version}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            OutpostRelease.objects.exclude(pk=self.pk).filter(
                is_default=True
            ).update(is_default=False)

    @classmethod
    def default(cls) -> "OutpostRelease | None":
        return cls.objects.filter(is_default=True).first() or cls.objects.first()


class NotificationChannel(TimestampedModel):
    """Where to send a status-change notification - one row per destination.

    ``kind`` selects the transport; ``config`` holds its target
    (``{"url": …}`` for webhook, ``{"recipients": […]}`` for email,
    ``{"chat_id": …, "message_thread_id": …}`` for Telegram).
    ``on_statuses`` optionally filters to transitions *into* the listed statuses
    (e.g. only ``["down", "degraded"]``); empty = every change.

    Credentials never stay in ``config`` - that column is returned by the API.
    They live in ``secrets`` (Fernet-encrypted, write-only in the serializer):
    the webhook URL of a Slack, Teams, Discord or webhook channel, the
    PagerDuty routing key and API key, and the Telegram bot token. ``save()`` moves a
    credential key found in ``config`` into ``secrets``, so no write path can
    leave one in the clear; senders read through :meth:`transport_config`.
    """

    #: Credential keys a sender needs, per kind - write-only, kept in ``secrets``.
    SECRET_KEYS = {
        "webhook": ("url",),
        "slack": ("url",),
        "teams": ("url",),
        "discord": ("url",),
        "pagerduty": ("routing_key", "api_key"),
        "telegram": ("bot_token",),
    }
    #: Keys that are never kept in (or returned from) ``config``, whatever the kind.
    CONFIG_SECRET_KEYS = ("url", "routing_key", "api_key")

    class Kind(models.TextChoices):
        WEBHOOK = "webhook", "Webhook"
        EMAIL = "email", "Email"
        SLACK = "slack", "Slack"
        TEAMS = "teams", "Microsoft Teams"
        DISCORD = "discord", "Discord"
        PAGERDUTY = "pagerduty", "PagerDuty"
        TELEGRAM = "telegram", "Telegram"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="notification_channels"
    )
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    config = models.JSONField(default=dict, blank=True)
    # Transport credentials - Fernet-encrypted, never serialised back out.
    # {"url": …} (webhook/Slack/Teams/Discord), {"routing_key": …, "api_key": …}
    # (PagerDuty), {"bot_token": …} (Telegram).
    secrets = EncryptedJSONField(default=dict, blank=True)
    on_statuses = models.JSONField(
        default=list,
        blank=True,
        help_text="Only notify on alerts in these check statuses; empty = all.",
    )
    min_severity = models.CharField(
        max_length=8,
        choices=[("critical", "Critical"), ("warning", "Warning"), ("info", "Info")],
        default="info",
        help_text="Only alerts at or above this severity reach this channel.",
    )
    # ── raw status-change notifications (independent of alert rules) ─────────
    # Opt-in: email/post every status change for matching IPs, without needing
    # an AlertRule. Either instantly (coalesced per check batch) or as a
    # periodic mini-digest every ``status_change_interval_minutes``.
    class StatusChangeMode(models.TextChoices):
        INSTANT = "instant", "Instant"
        BATCHED = "batched", "Batched (mini-digest)"

    send_status_changes = models.BooleanField(
        default=False,
        help_text="Send every status change for matching IPs, independent of "
        "alert rules.",
    )
    status_change_mode = models.CharField(
        max_length=8, choices=StatusChangeMode.choices,
        default=StatusChangeMode.BATCHED,
    )
    status_change_interval_minutes = models.PositiveIntegerField(
        default=30,
        help_text="Batched mode: how often to send the mini-digest.",
    )
    status_change_last_run = models.DateTimeField(null=True, blank=True)
    match_prefix = models.ForeignKey(
        "api.Prefix",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notification_channels",
        help_text="Only notify for IPs inside this subnet; blank = all.",
    )
    match_ip = models.ForeignKey(
        "api.IPAddress",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notification_channels",
        help_text="Only notify for this single IP; blank = all.",
    )
    match_device = models.ForeignKey(
        "api.Device",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notification_channels",
        help_text="Only notify for IPs assigned to this device; blank = all.",
    )
    # On-call (#245). Different kinds must all match, of one kind any; empty = no
    # limit. They count for every message of the channel.
    match_sites = models.ManyToManyField(
        "api.Site", blank=True, related_name="+",
        help_text="Only what is at one of these sites; empty = all.",
    )
    match_roles = models.ManyToManyField(
        "api.DeviceRole", blank=True, related_name="+",
        help_text="Only devices and virtual machines with one of these roles; empty = all.",
    )
    match_tags = models.ManyToManyField(
        "core.Tag", blank=True, related_name="+",
        help_text="Only addresses, devices and virtual machines with one of these tags; "
        "empty = all.",
    )
    oncall_teams = models.ManyToManyField(
        "oncall.OnCallTeam", blank=True, related_name="channels",
        help_text="Alerts also go to the person on call in these teams. Email: a mail to them. "
        "Microsoft Teams: they are mentioned. PagerDuty: gets the problems reported to them.",
    )
    oncall_turns = models.BooleanField(
        default=False, db_default=False,
        help_text="Microsoft Teams: also say when somebody else comes on call.",
    )
    oncall_problems = models.BooleanField(
        default=True, db_default=True,
        help_text="Microsoft Teams and PagerDuty: also send the problems reported to the "
        "on-call teams.",
    )
    sync_error = models.CharField(
        max_length=255, blank=True, default="", db_default="", editable=False,
        help_text="PagerDuty: why acknowledgements can't be read from there now.",
    )
    last_error = models.CharField(
        max_length=300, blank=True, default="", db_default="", editable=False,
        help_text="Why the last message of this channel wasn't sent; empty when it was.",
    )
    last_error_at = models.DateTimeField(null=True, blank=True, editable=False)
    # Auto-created by the per-prefix/IP "Notify me" shortcut - one shared channel
    # per scope, hidden from the manual channel list and cleaned up when its last
    # subscriber leaves. Distinguishes managed watches from admin-built channels.
    auto_created = models.BooleanField(default=False)
    enabled = models.BooleanField(default=True)
    # Whether ordinary users may opt themselves into this channel from the
    # Notifications page (self-assigned subscriptions). Admin/group subscriptions
    # do not require this.
    self_subscribable = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_notification_channels",
    )

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["tenant", "enabled"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "config" in update_fields:
            if self.seal_config_secrets() and update_fields is not None:
                kwargs["update_fields"] = {*update_fields, "secrets"}
        super().save(*args, **kwargs)

    def seal_config_secrets(self) -> bool:
        """Move credential keys out of ``config`` into the encrypted ``secrets``.
        A blank value is dropped without touching a stored secret. Returns
        whether ``config`` held any such key."""
        config = self.config if isinstance(self.config, dict) else {}
        found = [k for k in self.CONFIG_SECRET_KEYS if k in config]
        if not found:
            return False
        config = dict(config)
        secrets = dict(self.secrets or {})
        for key in found:
            value = config.pop(key)
            if isinstance(value, str):
                value = value.strip()
            if value:
                secrets[key] = value
        self.config, self.secrets = config, secrets
        return True

    def secret_set(self, key: str) -> bool:
        return bool((self.secrets or {}).get(key))

    def transport_config(self) -> dict:
        """``config`` plus the decrypted credentials - for senders only, never
        for anything that leaves the server."""
        cfg = dict(self.config or {})
        for key in self.CONFIG_SECRET_KEYS:
            value = (self.secrets or {}).get(key)
            if value:
                cfg[key] = value
        return cfg


class PagerDutyIncident(models.Model):
    """An alert or a reported problem that a PagerDuty channel sent and that is
    still open there. It is deleted when it is resolved. Only what has a row here
    is acknowledged or resolved in PagerDuty, or acknowledged from there
    (:mod:`monitoring.pagerduty_sync`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    channel = models.ForeignKey(
        NotificationChannel, on_delete=models.CASCADE, related_name="pagerduty_incidents")
    alert = models.ForeignKey(
        "monitoring.Alert", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    problem = models.ForeignKey(
        "problems.Problem", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    dedup_key = models.CharField(max_length=255)
    #: When it was sent. Empty for a problem that PagerDuty has not taken yet.
    sent_at = models.DateTimeField(null=True, blank=True)
    #: Both sides have the acknowledgement.
    acked_at = models.DateTimeField(null=True, blank=True)
    #: When the acknowledgement was taken back in Danbyte.
    cleared_at = models.DateTimeField(null=True, blank=True)
    #: The last acknowledgement read from PagerDuty, on its clock.
    seen_at = models.DateTimeField(null=True, blank=True)
    #: It is over here, and PagerDuty has not been told.
    over_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "PagerDuty incident"
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "alert", "problem"], name="uniq_pagerdutyincident",
                nulls_distinct=False),
            models.CheckConstraint(
                condition=models.Q(alert__isnull=False, problem__isnull=True)
                | models.Q(alert__isnull=True, problem__isnull=False),
                name="pagerdutyincident_one_subject"),
        ]

    def __str__(self) -> str:
        return self.dedup_key


class NotificationSubscription(TimestampedModel):
    """Who receives a channel's emails - a user or a whole group, on one channel.

    Subscriptions *add* recipients on top of the channel's free-text
    ``config.recipients``; :func:`monitoring.notify.resolve_recipients` merges
    them. ``mandatory`` marks an admin/group-assigned subscription that a member
    may **not** self-remove (the NOC-gets-DC-events case); a self-assigned
    subscription (``mandatory=False``, created by the user themselves) can be
    dropped from the Notifications page. Exactly one of ``user`` / ``group`` is
    set - a group subscription fans out to its members' emails at send time and
    is always mandatory from a member's point of view.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="notification_subscriptions"
    )
    channel = models.ForeignKey(
        NotificationChannel, on_delete=models.CASCADE, related_name="subscriptions"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
        related_name="notification_subscriptions",
    )
    group = models.ForeignKey(
        "auth.Group", on_delete=models.CASCADE, null=True, blank=True,
        related_name="notification_subscriptions",
    )
    mandatory = models.BooleanField(
        default=False,
        help_text="Admin/group-assigned - the subscriber cannot remove it.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="created_notification_subscriptions",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "user"], name="uniq_channel_user_subscription"
            ),
            models.UniqueConstraint(
                fields=["channel", "group"], name="uniq_channel_group_subscription"
            ),
        ]
        indexes = [models.Index(fields=["tenant", "channel"])]

    def clean(self):
        from django.core.exceptions import ValidationError

        if bool(self.user_id) == bool(self.group_id):
            raise ValidationError("Set exactly one of user or group.")

    def __str__(self) -> str:
        who = self.user_id and str(self.user) or f"group:{self.group_id}"
        return f"{who} → {self.channel_id}"


class AlertSeverity(models.TextChoices):
    CRITICAL = "critical", "Critical"
    WARNING = "warning", "Warning"
    INFO = "info", "Info"


class AlertStatus(models.TextChoices):
    FIRING = "firing", "Firing"
    RESOLVED = "resolved", "Resolved"


class AlertRule(TimestampedModel):
    """A policy deciding *which* check failures become alerts, and at what
    severity.

    Matchers are ANDed; an empty matcher field means "any". A failing check is
    evaluated against enabled rules in ``weight`` order; the first match sets the
    alert's severity. If a tenant has **no** enabled rules, the engine falls back
    to a sensible default (down/stale → critical, degraded → warning) so
    alerting works out of the box.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="alert_rules"
    )
    name = models.CharField(max_length=120)
    enabled = models.BooleanField(default=True)
    weight = models.PositiveIntegerField(
        default=100, help_text="Lower weights match first."
    )

    # Matchers - empty list / null = match anything.
    match_kinds = models.JSONField(
        default=list, blank=True, help_text="Check kinds this rule covers."
    )
    match_statuses = models.JSONField(
        default=list,
        blank=True,
        help_text="Bad statuses that trigger this rule (down/stale/degraded).",
    )
    match_tag_slugs = models.JSONField(
        default=list,
        blank=True,
        help_text="Only IPs carrying any of these tag slugs.",
    )
    match_prefix = models.ForeignKey(
        "api.Prefix",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="alert_rules",
        help_text="Only IPs inside this prefix.",
    )

    severity = models.CharField(
        max_length=8, choices=AlertSeverity.choices, default=AlertSeverity.WARNING
    )

    class Meta:
        ordering = ["weight", "name"]
        indexes = [models.Index(fields=["tenant", "enabled", "weight"])]

    def __str__(self) -> str:
        return f"{self.name} → {self.severity}"


class PortUtilizationRule(TimestampedModel):
    """Warn when a device's port fill crosses a line (issue follow-up to the
    port-utilization views).

    Scope is the AND of whichever of device / device type / role are set;
    all empty = every device in the tenant. Fired through ``notify_event``
    with cache hysteresis, exactly like prefix-utilization alerts - no
    second notification mechanism.
    """

    CONDITIONS = [
        ("above", "Utilization at or above threshold"),
        ("below", "Utilization at or below threshold"),
        ("no_ports", "Device has no ports at all"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="port_utilization_rules"
    )
    name = models.CharField(max_length=120)
    enabled = models.BooleanField(default=True)

    device = models.ForeignKey(
        "api.Device",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="port_utilization_rules",
        help_text="Only this device.",
    )
    device_type = models.ForeignKey(
        "api.DeviceType",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="port_utilization_rules",
        help_text="Only devices of this type.",
    )
    role = models.ForeignKey(
        "api.DeviceRole",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="port_utilization_rules",
        help_text="Only devices with this role.",
    )

    condition = models.CharField(max_length=8, choices=CONDITIONS)
    threshold_pct = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Percent used that trips the rule (above/below conditions).",
    )

    #: The conditions that compare against ``threshold_pct``.
    THRESHOLD_CONDITIONS = ("above", "below")

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["tenant", "enabled"])]
        constraints = [
            # An enabled above/below rule needs a threshold (#555). Disabled
            # rows are exempt so the upgrade can keep (and switch off) rules
            # saved without one instead of deleting them.
            models.CheckConstraint(
                condition=(
                    ~models.Q(condition__in=("above", "below"))
                    | models.Q(threshold_pct__isnull=False)
                    | models.Q(enabled=False)
                ),
                name="portutilrule_threshold_required",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.condition in self.THRESHOLD_CONDITIONS and self.threshold_pct is None:
            raise ValidationError(
                {"threshold_pct": "Required for above/below conditions."}
            )
        if self.threshold_pct is not None and self.threshold_pct > 100:
            raise ValidationError({"threshold_pct": "Must be 0-100."})


class Alert(TimestampedModel):
    """An open (or resolved) alerting condition - an *incident*, distinct from
    the raw transition log.

    One **firing** alert exists per ``dedup_key`` (the (IP, check) pair): a check
    going bad opens it, recovery resolves it. This is the stateful layer the
    Alerts page, ack/silence, and routing build on. The default severity comes
    from the bad status; alert rules (A2) refine it.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="alerts"
    )
    #: What it is about: an address, or an endpoint watched by its host name.
    #: Always one of the two; :attr:`where` names either.
    target_ip = models.ForeignKey(
        "api.IPAddress", on_delete=models.CASCADE, related_name="alerts",
        null=True, blank=True,
    )
    watched_endpoint = models.ForeignKey(
        "WatchedEndpoint", on_delete=models.CASCADE, related_name="alerts",
        null=True, blank=True,
    )
    template = models.ForeignKey(
        CheckTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="alerts",
    )
    rule = models.ForeignKey(
        "AlertRule",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="alerts",
        help_text="The rule that set this alert's severity (null = default policy).",
    )
    kind = models.CharField(max_length=32, choices=CheckKind.choices)

    dedup_key = models.CharField(
        max_length=120,
        help_text="Stable key for the alerting condition - (IP, check). One "
        "firing alert per key.",
    )
    severity = models.CharField(
        max_length=8, choices=AlertSeverity.choices, default=AlertSeverity.WARNING
    )
    status = models.CharField(
        max_length=8, choices=AlertStatus.choices, default=AlertStatus.FIRING
    )
    check_status = models.CharField(
        max_length=8,
        choices=CheckStatus.choices,
        help_text="The bad status that opened/sustains this alert.",
    )

    opened_at = models.DateTimeField(default=timezone.now)
    last_status_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)
    last_notified_at = models.DateTimeField(null=True, blank=True)
    detail = models.JSONField(default=dict, blank=True)

    # ─── acknowledgement (A4) ────────────────────────────────────────────
    # A firing alert can be acked so the team knows someone owns it. Acked
    # alerts stay firing but are excluded from re-notification.
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="acknowledged_alerts",
    )
    #: Set instead when it was done from an on-call mail (:mod:`oncall.links`).
    acknowledged_by_contact = models.ForeignKey(
        "api.Contact", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    #: Set instead when it was done in another system: "Ann Holm (PagerDuty)".
    acknowledged_by_other = models.CharField(
        max_length=160, blank=True, default="", db_default="")
    ack_note = models.CharField(max_length=255, blank=True, default="")

    # ─── notification lifecycle (A5) ─────────────────────────────────────
    notify_count = models.PositiveIntegerField(
        default=0, help_text="How many times this alert has been notified."
    )
    flapping = models.BooleanField(
        default=False,
        help_text="Condition is opening/clearing repeatedly - renotify is paused.",
    )
    escalated = models.BooleanField(
        default=False,
        help_text="Bumped to critical after firing unacked past the threshold.",
    )

    # ─── root cause (#450) ───────────────────────────────────────────────
    #: sent - announced as always (and every row written before this
    #: existed); held - waiting for its upstreams until ``notify_after``;
    #: explained - a down upstream accounts for it, never announced on its
    #: own; withheld - it cleared while held, so nothing was ever sent.
    NOTIFY_SENT = "sent"
    NOTIFY_HELD = "held"
    NOTIFY_EXPLAINED = "explained"
    NOTIFY_WITHHELD = "withheld"
    NOTIFY_STATES = [
        (NOTIFY_SENT, "Sent"),
        (NOTIFY_HELD, "Held"),
        (NOTIFY_EXPLAINED, "Explained"),
        (NOTIFY_WITHHELD, "Withheld"),
    ]
    notify_state = models.CharField(
        max_length=10, choices=NOTIFY_STATES, default=NOTIFY_SENT,
        db_default=NOTIFY_SENT,
    )
    notify_after = models.DateTimeField(null=True, blank=True)
    root_cause = models.ForeignKey(
        "RootCauseIncident", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="alerts",
        help_text="The incident whose root device explains this alert.",
    )

    class Meta:
        ordering = ["-opened_at"]
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "severity", "status"]),
            models.Index(fields=["dedup_key", "status"]),
            # Alerts are kept: the per-day charts (dashboard, monitoring
            # overview) read a window of them, not the whole history.
            models.Index(fields=["tenant", "opened_at"], name="alert_tenant_opened_idx"),
            models.Index(
                fields=["tenant", "resolved_at"],
                condition=models.Q(resolved_at__isnull=False),
                name="alert_tenant_resolved_idx",
            ),
            # The release sweep's read: held alerts that are due.
            models.Index(
                fields=["notify_after"],
                condition=models.Q(notify_state="held"),
                name="alert_held_due_idx",
            ),
        ]
        constraints = [
            # At most one firing alert per condition.
            models.UniqueConstraint(
                fields=["tenant", "dedup_key"],
                condition=models.Q(status="firing"),
                name="uniq_firing_alert_per_key",
            ),
            models.CheckConstraint(
                condition=models.Q(target_ip__isnull=False)
                | models.Q(watched_endpoint__isnull=False),
                name="alert_is_about_something",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.severity} {self.where} {self.check_status} ({self.status})"

    @property
    def where(self) -> str:
        """The address, or the endpoint as ``host:port``: for people."""
        if self.target_ip_id:
            return self.target_ip.ip_address
        return str(self.watched_endpoint) if self.watched_endpoint_id else ""

    @property
    def address(self) -> str:
        """Its address, for what matches by address; "" for a host name."""
        if self.target_ip_id:
            return self.target_ip.ip_address
        host = self.watched_endpoint.host if self.watched_endpoint_id else ""
        try:
            return str(ipaddress.ip_address(host))
        except ValueError:
            return ""


class RootCauseIncident(TimestampedModel):
    """One down device explaining the alerts of the devices behind it (#450).

    Opened when the first alert is explained by ``device``; ``recovering``
    once the device is no longer down, and resolved when it has stayed up
    through the hold. At most one open or recovering incident per device.
    The counts are refreshed by the release sweep; ``detail`` keeps the
    explained device ids and the delivery notes."""

    OPEN = "open"
    RECOVERING = "recovering"
    RESOLVED = "resolved"
    STATUSES = [(OPEN, "Open"), (RECOVERING, "Recovering"), (RESOLVED, "Resolved")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="root_cause_incidents"
    )
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="root_cause_incidents"
    )
    status = models.CharField(max_length=10, choices=STATUSES, default=OPEN)
    opened_at = models.DateTimeField(default=timezone.now)
    recovering_since = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    #: The "opened" message is due at ``announce_at`` (one hold after the
    #: first explained alert, so the burst is counted) and went out at
    #: ``announced_at``; ``recovery_announced_at`` the same for "resolved".
    announce_at = models.DateTimeField(null=True, blank=True)
    announced_at = models.DateTimeField(null=True, blank=True)
    recovery_announced_at = models.DateTimeField(null=True, blank=True)
    explained_count = models.PositiveIntegerField(default=0)
    already_alerted_count = models.PositiveIntegerField(default=0)
    reduced_count = models.PositiveIntegerField(default=0)
    merged_into = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="merged",
    )
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    ack_note = models.CharField(max_length=255, blank=True, default="")
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-opened_at"]
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "opened_at"], name="rootcause_tenant_opened_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "device"],
                condition=models.Q(status__in=["open", "recovering"]),
                name="uniq_live_rootcause_per_device",
            )
        ]

    def __str__(self) -> str:
        return f"root cause {self.device_id} ({self.status})"


class Silence(TimestampedModel):
    """A time-bounded mute over matching alerts - also the maintenance-window
    primitive (a silence whose window is in the future is planned downtime).

    While a silence is *active* (``starts_at`` ≤ now < ``ends_at``) and its
    matchers cover an alert, that alert is still opened/tracked but **no
    notifications are sent** for it. Matchers mirror ``AlertRule`` (kinds /
    statuses / tag slugs / prefix) plus an optional single target IP; empty
    matchers = "everything" (a blanket maintenance window).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="silences"
    )
    reason = models.CharField(max_length=255, blank=True, default="")

    # Matchers - empty list / null = match anything.
    match_kinds = models.JSONField(default=list, blank=True)
    match_statuses = models.JSONField(default=list, blank=True)
    match_tag_slugs = models.JSONField(default=list, blank=True)
    match_prefix = models.ForeignKey(
        "api.Prefix",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="silences",
    )
    match_ip = models.ForeignKey(
        "api.IPAddress",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="silences",
    )

    #: Devices whose IPs this silence covers (empty = no device restriction).
    #: The matcher a maintenance window uses: suppress the impacted devices,
    #: not the whole tenant.
    match_devices = models.ManyToManyField(
        "api.Device", blank=True, related_name="silences"
    )

    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_silences",
    )

    class Meta:
        ordering = ["-starts_at"]
        indexes = [models.Index(fields=["tenant", "starts_at", "ends_at"])]

    def __str__(self) -> str:
        return f"silence {self.reason or self.id} [{self.starts_at}–{self.ends_at}]"

    def is_active(self, now=None) -> bool:
        now = now or timezone.now()
        return self.starts_at <= now < self.ends_at


#: The histogram edges, in ms: a latency objective's threshold is one of them.
LATENCY_EDGES = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000)


class _CheckRollup(models.Model):
    """What one check did over one bucket of time, kept after the raw rows go.

    Seconds are stored per status, not as an up/down verdict: whether
    degraded counts as up, or stale as unmeasured, is a reading of these
    numbers (monitoring.rollups.classify), so a rule can change without
    rewriting history. Latency is this check's own - never mixed with other
    kinds - with the spikes counted against its own baseline.

    Keyed on the address and template rather than the CheckState row, which
    is recreated when a policy rematerialises; both are SET_NULL so the
    history outlives a deleted address or template.
    """

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="+", db_index=False
    )
    target_ip = models.ForeignKey(
        "api.IPAddress", on_delete=models.SET_NULL, null=True, related_name="+",
        db_index=False,
    )
    template = models.ForeignKey(
        CheckTemplate, on_delete=models.SET_NULL, null=True, related_name="+",
        db_index=False,
    )
    kind = models.CharField(max_length=32)
    bucket = models.DateTimeField()
    up_s = models.FloatField(default=0)
    down_s = models.FloatField(default=0)
    degraded_s = models.FloatField(default=0)
    stale_s = models.FloatField(default=0)
    #: Unknown and skipped: time nobody measured.
    unknown_s = models.FloatField(default=0)
    #: Entries into down from anything else, stale included. Figures read
    #: ``blind_incidents``, where down and stale are one outage.
    incidents = models.PositiveIntegerField(default=0)
    #: Entries into down or stale from anything else: the incidents, as stale
    #: counts as down.
    blind_incidents = models.PositiveIntegerField(default=0, db_default=0)
    samples = models.PositiveIntegerField(default=0)
    lat_min = models.FloatField(null=True)
    lat_avg = models.FloatField(null=True)
    lat_p50 = models.FloatField(null=True)
    lat_p95 = models.FloatField(null=True)
    lat_p99 = models.FloatField(null=True)
    lat_max = models.FloatField(null=True)
    spikes = models.PositiveIntegerField(default=0)
    #: A cumulative latency histogram: probes answered within each edge of
    #: LATENCY_EDGES, out of ``lat_hist_n``. Cumulative counts add across
    #: rows, so "the share under 20 ms" is lat_le_20 / lat_hist_n over any
    #: window. Rows written before the histogram existed have lat_hist_n = 0
    #: and drop out of that share instead of counting as slow.
    lat_hist_n = models.PositiveIntegerField(default=0)
    lat_le_1 = models.PositiveIntegerField(default=0)
    lat_le_2 = models.PositiveIntegerField(default=0)
    lat_le_5 = models.PositiveIntegerField(default=0)
    lat_le_10 = models.PositiveIntegerField(default=0)
    lat_le_20 = models.PositiveIntegerField(default=0)
    lat_le_50 = models.PositiveIntegerField(default=0)
    lat_le_100 = models.PositiveIntegerField(default=0)
    lat_le_200 = models.PositiveIntegerField(default=0)
    lat_le_500 = models.PositiveIntegerField(default=0)
    lat_le_1000 = models.PositiveIntegerField(default=0)
    lat_le_2000 = models.PositiveIntegerField(default=0)
    lat_le_5000 = models.PositiveIntegerField(default=0)
    #: The bucket is over and was computed after it ended. An open bucket is
    #: refreshed on every run.
    closed = models.BooleanField(default=False)

    class Meta:
        abstract = True


class CheckRollupHourly(_CheckRollup):
    """One check, one hour. Kept MONITORING_ROLLUP_HOURLY_RETENTION_DAYS."""

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["target_ip", "template", "bucket"],
                name="uniq_rolluphourly_ip_template_bucket",
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "bucket"]),
            models.Index(fields=["target_ip", "template", "-bucket"]),
        ]


class CheckRollupDaily(_CheckRollup):
    """One check, one UTC day. Never pruned - one row per check per day is
    the durable record an SLA period is computed from."""

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["target_ip", "template", "bucket"],
                name="uniq_rollupdaily_ip_template_bucket",
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "bucket"]),
            models.Index(fields=["target_ip", "template", "-bucket"]),
        ]


class StateTransition(models.Model):
    """Append-only log of status changes - drives the history timeline and
    transition notifications (Up→Down etc.)."""

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="check_transitions"
    )
    target_ip = models.ForeignKey(
        "api.IPAddress", on_delete=models.CASCADE, related_name="check_transitions"
    )
    template = models.ForeignKey(
        CheckTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transitions",
    )
    kind = models.CharField(max_length=32, choices=CheckKind.choices)

    from_status = models.CharField(max_length=8, choices=CheckStatus.choices)
    to_status = models.CharField(max_length=8, choices=CheckStatus.choices)
    at = models.DateTimeField(default=timezone.now, db_index=True)
    detail = models.JSONField(default=dict, blank=True)
    #: The engine whose answer caused the change - null for the core's own
    #: workers, and for every row written before this existed, which the UI
    #: reads as local. History that cannot say who saw a host go down is
    #: history an operator has to distrust.
    engine = models.ForeignKey(
        "MonitoringEngine", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="transitions",
    )

    class Meta:
        ordering = ["-at"]
        indexes = [
            models.Index(fields=["target_ip", "-at"]),
            models.Index(fields=["tenant", "-at"]),
        ]

    def __str__(self) -> str:
        return f"{self.target_ip_id} {self.from_status}→{self.to_status} @ {self.at:%Y-%m-%d %H:%M}"


# ─── SNMP profiles + observed device facts (discovery, issue #84) ───────────


class SnmpProfile(TimestampedModel):
    """Reusable SNMP credentials (v1/v2c/v3), named per tenant and selected when
    polling a device for observed facts. Mirrors ``CheckTemplate``'s
    ``params`` / ``secret_params`` split - secrets are encrypted at rest and
    never returned by the API.
    """

    VERSION_CHOICES = [("v1", "v1"), ("v2c", "v2c"), ("v3", "v3")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="snmp_profiles"
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    version = models.CharField(max_length=4, default="v2c", choices=VERSION_CHOICES)
    params = models.JSONField(
        default=dict,
        blank=True,
        help_text="Non-secret SNMP config: port, and for v3 username / "
        "auth_proto / priv_proto.",
    )
    secret_params = EncryptedJSONField(
        help_text="Credentials - v2c community, or v3 auth_key / priv_key. "
        "Encrypted at rest; never returned by the API.",
    )
    timeout_ms = models.PositiveIntegerField(default=2000)
    is_default = models.BooleanField(
        default=False,
        help_text="Used when a device poll does not name a profile.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_snmpprofile_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # At most one default per tenant: marking this profile default demotes any
        # previous one, so switching the default actually switches it (resolution
        # picks .filter(is_default=True).first(), which would otherwise be stuck
        # on whichever sorted first).
        if self.is_default:
            SnmpProfile.objects.filter(tenant=self.tenant, is_default=True).exclude(
                pk=self.pk
            ).update(is_default=False)


class DeviceSnmp(TimestampedModel):
    """Per-device *observed* SNMP state: the read-only system facts last polled
    from the device. Stored separately from the ``api.Device`` source-of-truth
    fields - discovery never overwrites intent (reconciliation is a later
    phase; see issue #84).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="device_snmp"
    )
    # Target is a physical Device *or* a VirtualMachine (a virtual router /
    # appliance) - exactly one, enforced by the constraint below. Both stay
    # nullable so existing device rows are untouched and VM rows slot in.
    device = models.OneToOneField(
        "api.Device", on_delete=models.CASCADE, related_name="snmp",
        null=True, blank=True,
    )
    vm = models.OneToOneField(
        "api.VirtualMachine", on_delete=models.CASCADE, related_name="snmp",
        null=True, blank=True,
    )
    profile = models.ForeignKey(
        SnmpProfile, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="device_states",
    )
    data = models.JSONField(
        default=dict, blank=True,
        help_text="Observed system facts (sys_name, sys_descr, sys_uptime, …).",
    )
    interfaces = models.JSONField(
        default=list, blank=True,
        help_text="Observed interfaces from ifTable/ifXTable (per-ifIndex dicts).",
    )
    neighbors = models.JSONField(
        default=list, blank=True,
        help_text="LLDP neighbours: [{local_port, remote_device, remote_port}].",
    )
    arp = models.JSONField(
        default=list, blank=True,
        help_text="ARP table: [{ip, mac, if_index}] from ipNetToMediaTable.",
    )
    fdb = models.JSONField(
        default=list, blank=True,
        help_text="MAC-address table: [{mac, if_index}] from the bridge "
        "forwarding table (dot1dTpFdbPort + dot1dBasePortIfIndex).",
    )
    sensors = models.JSONField(
        default=list, blank=True,
        help_text="Last custom-sensor readings: [{sensor, name, raw, status}].",
    )
    reachable = models.BooleanField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    polled_at = models.DateTimeField(null=True, blank=True)
    # ─── MAC tracking (#284) ─────────────────────────────────────────────
    # The forwarding table itself lives in MacSighting rows; these say how
    # the last read went. An empty ``fdb_meta`` means the MAC pipeline has
    # never processed this row (polled before 0.17), so the JSON ``fdb`` /
    # ``arp`` above are still its only MAC data.
    fdb_polled_at = models.DateTimeField(
        null=True, blank=True,
        help_text="The last complete MAC-table read.",
    )
    fdb_meta = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
        help_text="How the last MAC-table read went: source, complete, "
        "truncated, VLAN and port mapping, drop counts, error.",
    )
    mac_ports = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
        help_text="Per-port summary of the last read: {port_key: {if_index, "
        "name, count, lldp, lag}}. Uplinks are classified from it on read.",
    )

    class Meta:
        ordering = ["-polled_at"]
        constraints = [
            models.CheckConstraint(
                name="devicesnmp_device_xor_vm",
                condition=(
                    models.Q(device__isnull=False, vm__isnull=True)
                    | models.Q(device__isnull=True, vm__isnull=False)
                ),
            )
        ]

    @property
    def target(self):
        return self.device or self.vm

    def __str__(self) -> str:
        return f"SNMP({self.device_id or self.vm_id})"


class InterfaceLink(models.Model):
    """Whether the link of one interface was up at the last SNMP poll that
    returned it (#616): one row per interface, so that a rule can ask it of
    250,000 of them.

    Written only by ``monitoring.links.record_links``, and only when something
    changed. How old it is, is therefore not in the row: it is as old as the last
    poll of ``snmp``, and says nothing once that poll failed. The names and the
    host are the ones it was matched with. A row whose interface has others by
    now is not valid (``monitoring.links.link_state``), until the next poll.
    Observed data: not audited, never search-indexed.
    """

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    interface = models.OneToOneField(
        "api.Interface", on_delete=models.CASCADE, null=True, related_name="observed_link",
    )
    vm_interface = models.OneToOneField(
        "api.VMInterface", on_delete=models.CASCADE, null=True, related_name="observed_link",
    )
    #: The poll that says so: the host's own, or that of its stack's owner.
    snmp = models.ForeignKey(DeviceSnmp, on_delete=models.CASCADE, related_name="links")
    host_id = models.UUIDField()
    name = models.CharField(max_length=64)
    snmp_name = models.CharField(max_length=128, blank=True, default="")
    up = models.BooleanField()
    since = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="interfacelink_one_interface",
                condition=(
                    models.Q(interface__isnull=False, vm_interface__isnull=True)
                    | models.Q(interface__isnull=True, vm_interface__isnull=False)
                ),
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} {'up' if self.up else 'down'}"


class MacSighting(models.Model):
    """One MAC on one switch port in one VLAN, for as long as it stays there
    (#284).

    Written only by ``monitoring.mac_tables.record_mac_tables`` from a
    reachable poll. A row opens when the MAC first appears on the port,
    ``last_seen`` follows every poll that still reports it, and ``gone_at``
    closes it once a complete read no longer does - so a move is one closed
    row and one open one, and that pair is the history. Observed data:
    high churn, never audited, never search-indexed, pruned after the
    tenant's retention window.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Every read filters on tenant first; the composite indexes below lead
    # with it, so the FK's own single-column index would only cost writes.
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="+", db_index=False
    )
    # Whose poll reported it - the stack owner for a virtual chassis.
    polled_device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="mac_sightings_polled"
    )
    # The member that owns the port (the polled device when standalone).
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="mac_sightings"
    )
    interface = models.ForeignKey(
        "api.Interface", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="mac_sightings",
    )
    # Normalised observed ifName (ifDescr fallback): survives ifIndex
    # renumbering, which the agent is free to do on a reboot.
    port_key = models.CharField(max_length=128)
    port_name = models.CharField(max_length=128, blank=True, default="")
    if_index = models.CharField(max_length=16, blank=True, default="")
    # Null = unknown: a shared FDB, or an agent too old to say.
    vlan_vid = models.PositiveSmallIntegerField(null=True, blank=True)
    fdb_id = models.PositiveIntegerField(null=True, blank=True)
    mac = models.CharField(max_length=17)  # canonical lowercase colon form
    status = models.CharField(max_length=8, blank=True, default="")
    first_seen = models.DateTimeField()
    # Not indexed on purpose: the per-poll bump then stays a HOT update.
    last_seen = models.DateTimeField()
    gone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["polled_device", "port_key", "vlan_vid", "mac"],
                condition=models.Q(gone_at__isnull=True),
                nulls_distinct=False,
                name="uniq_macsighting_present",
            ),
        ]
        indexes = [
            # Location (present rows) and the MAC page's history (gone rows
            # too) both look a MAC up by address.
            models.Index(fields=["tenant", "mac"], name="macsighting_tenant_mac"),
            # The daily prune.
            models.Index(
                fields=["tenant", "gone_at"],
                condition=models.Q(gone_at__isnull=False),
                name="macsighting_gone",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.mac} on {self.port_name or self.port_key}"


class NetworkNeighbor(models.Model):
    """What a switch says is on the other end of one of its ports, over LLDP or
    CDP (#581): one row per neighbour and port.

    Written by ``monitoring.neighbors.record_neighbors`` from a reachable poll.
    ``last_seen`` follows every poll that reports the neighbour; ``gone_at`` is
    set once a complete read no longer does, and cleared if it returns, so
    ``first_seen`` and ``ignored`` outlive a reboot. Which device it is is
    looked up over the whole tenant: a reader who may not view that device is
    told so, never that it is unknown. Observed data, like
    :class:`MacSighting`: not audited, pruned after the MAC retention window.
    """

    MAC, ADDRESS, NAME, USER = "mac", "address", "name", "user"
    MATCHED_BY = [
        (MAC, "MAC address"), (ADDRESS, "Management address"), (NAME, "Name"),
        (USER, "Chosen by hand"),
    ]

    SWITCH, AP, PHONE, OTHER = "switch", "ap", "phone", "other"
    KINDS = [
        (SWITCH, "Switch or router"), (AP, "Access point"), (PHONE, "Phone"), (OTHER, "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="+", db_index=False
    )
    # Whose poll reported it - the stack owner for a virtual chassis.
    polled_device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="neighbors_polled"
    )
    # The member that owns the port (the polled device when standalone).
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="neighbors"
    )
    interface = models.ForeignKey(
        "api.Interface", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="neighbors",
    )
    #: Found by following neighbours (``discovery.follow``): the unknown box
    #: that reported this one. ``device`` is then the documented device the
    #: way there started from, so who may see the row does not change, and
    #: ``port_name`` is a port of that box. Cleared once it is a device.
    seen_by = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True, related_name="found",
    )
    port_key = models.CharField(max_length=128)
    port_name = models.CharField(max_length=128, blank=True, default="")
    #: What tells this neighbour from another on the same port: its MAC, else
    #: its chassis id, else its name or address.
    remote_key = models.CharField(max_length=255)
    name = models.CharField(max_length=255, blank=True, default="")
    mac = models.CharField(max_length=17, blank=True, default="")
    chassis_id = models.CharField(max_length=255, blank=True, default="")
    remote_port = models.CharField(max_length=255, blank=True, default="")
    #: The port's own name when the neighbour gives it apart from a description.
    remote_port_id = models.CharField(max_length=255, blank=True, default="")
    address = models.GenericIPAddressField(null=True, blank=True)
    addresses = models.JSONField(default=list, blank=True)
    platform = models.CharField(max_length=255, blank=True, default="")
    serial = models.CharField(max_length=128, blank=True, default="")
    description = models.TextField(blank=True, default="")
    #: LLDP capability names: bridge, router, telephone, wlan…
    capabilities = models.JSONField(default=list, blank=True)
    protocols = models.JSONField(default=list, blank=True)
    kind = models.CharField(max_length=8, choices=KINDS, default=OTHER)

    matched_device = models.ForeignKey(
        "api.Device", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="seen_by_neighbors",
    )
    matched_by = models.CharField(max_length=8, blank=True, default="", choices=MATCHED_BY)
    #: Device ids when more than one fits: a person picks.
    candidates = models.JSONField(default=list, blank=True)
    ignored = models.BooleanField(default=False)
    ignored_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    gone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["polled_device", "port_key", "remote_key"], name="uniq_neighbor_port",
            ),
        ]
        indexes = [
            # The list and the map: what is there now and is no device.
            models.Index(
                fields=["tenant", "device"], name="neighbor_unknown",
                condition=models.Q(gone_at__isnull=True, matched_device__isnull=True),
            ),
            models.Index(fields=["tenant", "remote_key"], name="neighbor_remote_key"),
        ]

    def __str__(self) -> str:
        return f"{self.label} on {self.port_name or self.port_key}"

    @property
    def label(self) -> str:
        """What to call it: its name, else its address, else its MAC or id."""
        return self.name or self.address or self.mac or self.chassis_id


class ArpSighting(models.Model):
    """One IP↔MAC pair in one device's (or VM's) ARP table (#284). Same
    life cycle as :class:`MacSighting`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="+", db_index=False
    )
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, null=True, blank=True,
        related_name="arp_sightings",
    )
    vm = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.CASCADE, null=True, blank=True,
        related_name="arp_sightings",
    )
    # The L3 port / SVI the entry was learned on, when Danbyte has it.
    interface = models.ForeignKey(
        "api.Interface", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="arp_sightings",
    )
    if_index = models.CharField(max_length=16, blank=True, default="")
    ip = models.GenericIPAddressField()
    mac = models.CharField(max_length=17)
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    gone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="arpsighting_device_xor_vm",
                condition=(
                    models.Q(device__isnull=False, vm__isnull=True)
                    | models.Q(device__isnull=True, vm__isnull=False)
                ),
            ),
            models.UniqueConstraint(
                fields=["device", "ip", "mac"],
                condition=models.Q(gone_at__isnull=True, device__isnull=False),
                name="uniq_arpsighting_device_present",
            ),
            models.UniqueConstraint(
                fields=["vm", "ip", "mac"],
                condition=models.Q(gone_at__isnull=True, vm__isnull=False),
                name="uniq_arpsighting_vm_present",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "mac"], name="arpsighting_tenant_mac"),
            models.Index(
                fields=["tenant", "ip"],
                condition=models.Q(gone_at__isnull=True),
                name="arpsighting_present_ip",
            ),
            models.Index(
                fields=["tenant", "gone_at"],
                condition=models.Q(gone_at__isnull=False),
                name="arpsighting_gone",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.ip} is {self.mac}"


class SnmpSensor(TimestampedModel):
    """A reusable, user-defined SNMP reading that maps to hardware health.

    SNMP has no standard disk/PSU/fan health MIB - every vendor uses its own
    OIDs (Dell OpenManage, HPE, Supermicro, Synology…). This is the escape
    hatch: define an ``oid``, whether to WALK it (a table column, one value
    per component) or GET it (a single scalar), a ``value_map`` from the raw
    SNMP value to a status slug, and which inventory ``item_kind`` /
    ``name_template`` the readings describe. Bound to a ``device_type`` (or
    all types), it flips the matching inventory items' statuses on every poll
    - using the device's own SNMP profile, so no extra credentials.
    """

    KIND_CHOICES = [
        ("disk", "Disk"), ("cpu", "CPU"), ("ram", "RAM"), ("psu", "PSU"),
        ("fan", "Fan"), ("gpu", "GPU"), ("controller", "Controller"),
        ("other", "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="snmp_sensors"
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    description = models.CharField(max_length=255, blank=True, default="")
    device_type = models.ForeignKey(
        "api.DeviceType", on_delete=models.CASCADE, null=True, blank=True,
        related_name="snmp_sensors",
        help_text="Limit to one device type; blank applies to all.",
    )
    oid = models.CharField(
        max_length=255,
        help_text="Numeric OID - a table column base to WALK, or a scalar to GET.",
    )
    walk = models.BooleanField(
        default=True,
        help_text="Walk a table column (one reading per component) vs GET a "
        "single scalar.",
    )
    item_kind = models.CharField(
        max_length=16, choices=KIND_CHOICES, default="disk"
    )
    name_template = models.CharField(
        max_length=128, default="{kind} {index}",
        help_text="How each reading names/matches its inventory item; "
        "{index} = the walk index, {kind} = the item kind.",
    )
    value_map = models.JSONField(
        default=dict, blank=True,
        help_text='Raw SNMP value → status slug, e.g. {"3": "active", '
        '"4": "failed"}. Unmapped values leave the status unchanged.',
    )
    absent_status = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Status slug for items this sensor covers but the agent never "
        "reported - the empty bays a chassis template stamped. Blank leaves "
        "them alone. Only applied after a poll that actually returned readings, "
        "so a timeout can't mark real hardware missing.",
    )
    APPLY_DRIFT = "drift"
    APPLY_AUTO = "auto"
    APPLY_CHOICES = [
        (APPLY_DRIFT, "Surface as drift - you accept it"),
        (APPLY_AUTO, "Apply automatically"),
    ]
    apply_mode = models.CharField(
        max_length=8, choices=APPLY_CHOICES, default=APPLY_DRIFT,
        help_text="What a reading does to the source of truth. 'drift' keeps "
        "readings observed-only and lists the difference for review - Danbyte's "
        "normal contract, and the only mode that can't overwrite a status you "
        "set. 'auto' writes straight through, for health you want acted on with "
        "no one watching.",
    )
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_snmpsensor_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class RedfishEndpoint(TimestampedModel):
    """A device's BMC, reachable over Redfish (DMTF's management REST API -
    what iDRAC, iLO, XClarity, Supermicro and UCS all speak). Config + the
    last observed inventory in one per-device row.

    The collector reads Systems → Storage → Drives, Processors, Memory and
    Chassis → Power/Thermal, then reconciles the parts into the device's
    inventory items (create/update by serial, health → lifecycle status).
    Observed facts never overwrite user intent beyond the documented
    reconcile rules.

    Security: BMCs live on management (RFC1918) networks, which the outbound
    SSRF guard rightly blocks for user-supplied URLs. A Redfish endpoint is
    ADMIN-CONFIGURED (device change permission), pinned to this one host, and
    fetched with redirects disabled - that is the deliberate, scoped
    private-IP allowance. Loopback/link-local stay blocked.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="redfish_endpoints"
    )
    device = models.OneToOneField(
        "api.Device", on_delete=models.CASCADE, related_name="redfish"
    )
    host = models.CharField(
        max_length=255, help_text="BMC address (IP or hostname)."
    )
    port = models.PositiveIntegerField(default=443)
    verify_tls = models.BooleanField(
        default=False,
        help_text="BMCs almost always present self-signed certificates; "
        "enable only when yours carry a trusted chain.",
    )
    secret_params = EncryptedJSONField(
        help_text="BMC credentials: {username, password}. Encrypted at rest; "
        "never returned by the API.",
    )
    enabled = models.BooleanField(default=True)
    timeout_ms = models.PositiveIntegerField(default=8000)

    # Last observed state (the collector writes these).
    data = models.JSONField(
        default=dict, blank=True,
        help_text="Observed hardware: {drives: [...], processors: [...], "
        "memory: [...], psus: [...], fans: [...], system: {...}}.",
    )
    reachable = models.BooleanField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    polled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["device__name"]

    def __str__(self) -> str:
        return f"Redfish({self.device_id} @ {self.host})"


class SnmpProfileBinding(TimestampedModel):
    """Assigns an ``SnmpProfile`` at a level of the device hierarchy. When a
    device is polled the effective profile resolves most-specific first:
    **device → device role → device type → location (→ parents) → site →
    tenant default**. The location/site levels let an Outpost at a site poll its
    local devices with site-scoped credentials.

    Kept on the monitoring side (referencing api ids by ``object_id``) so the
    ``api`` app never depends on ``monitoring`` - same direction as every other
    monitoring↔api link.
    """

    SCOPE_DEVICE = "device"
    SCOPE_ROLE = "device_role"
    SCOPE_TYPE = "device_type"
    SCOPE_LOCATION = "location"
    SCOPE_SITE = "site"
    # VM (virtual router / appliance) scopes - #13.
    SCOPE_VM = "vm"
    SCOPE_PLATFORM = "platform"
    SCOPE_CLUSTER = "cluster"
    SCOPE_CHOICES = [
        (SCOPE_DEVICE, "Device"),
        (SCOPE_ROLE, "Device role"),
        (SCOPE_TYPE, "Device type"),
        (SCOPE_LOCATION, "Location"),
        (SCOPE_SITE, "Site"),
        (SCOPE_VM, "Virtual machine"),
        (SCOPE_PLATFORM, "Platform"),
        (SCOPE_CLUSTER, "Cluster"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="snmp_bindings"
    )
    profile = models.ForeignKey(
        SnmpProfile, on_delete=models.CASCADE, related_name="bindings"
    )
    scope = models.CharField(max_length=16, choices=SCOPE_CHOICES)
    object_id = models.UUIDField(
        help_text="id of the device / role / type / vm / platform / cluster."
    )
    target = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Poll this address instead of the device's own IPs (device "
        "scope only) - e.g. a BMC or a management address the agent listens "
        "on. Blank resolves management IP → primary IP → resolvable name.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "scope", "object_id"],
                name="uniq_snmpbinding_scope_object",
            )
        ]
        indexes = [models.Index(fields=["tenant", "scope", "object_id"])]

    def __str__(self) -> str:
        return f"{self.scope}:{self.object_id} → {self.profile_id}"



class SnmpVrfBinding(TimestampedModel):
    """The default VRF SNMP-discovered addresses land in, at one level of the
    device hierarchy. Resolution is most-specific first: **device → device
    role → device type → site → tenant default** (the tenant default lives on
    :class:`MonitoringSettings`). Only consulted when the interface itself
    carries no VRF - an explicit interface VRF always wins.

    Same api-by-object_id shape as :class:`SnmpProfileBinding`, for the same
    reason: ``api`` never imports ``monitoring``.
    """

    SCOPE_DEVICE = "device"
    SCOPE_ROLE = "device_role"
    SCOPE_TYPE = "device_type"
    SCOPE_SITE = "site"
    SCOPE_CHOICES = [
        (SCOPE_DEVICE, "Device"),
        (SCOPE_ROLE, "Device role"),
        (SCOPE_TYPE, "Device type"),
        (SCOPE_SITE, "Site"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="snmp_vrf_bindings"
    )
    scope = models.CharField(max_length=16, choices=SCOPE_CHOICES)
    object_id = models.UUIDField()
    vrf = models.ForeignKey(
        "api.VRF", on_delete=models.CASCADE, related_name="snmp_vrf_bindings"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "scope", "object_id"],
                name="uniq_snmpvrfbinding_scope_object",
            )
        ]

    def __str__(self) -> str:
        return f"{self.scope}:{self.object_id} → {self.vrf_id}"

class SnmpInterfaceSample(TimestampedModel):
    """A point-in-time read of an interface's HC octet counters, for computing
    utilisation over time (rate = Δoctets / Δt). Written on every poll; the
    series drives the per-interface sparklines (#84, Phase 2)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="snmp_samples"
    )
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="snmp_samples",
        null=True, blank=True,
    )
    vm = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.CASCADE,
        related_name="snmp_samples", null=True, blank=True,
    )
    if_index = models.CharField(max_length=32)
    # ifHCInOctets/ifHCOutOctets are SNMP Counter64 - unsigned 64-bit (up to
    # 1.8e19), which overflows a signed Postgres bigint (max 9.2e18). Store as a
    # 20-digit integer-valued decimal so a large counter can't crash the poll.
    in_octets = models.DecimalField(max_digits=20, decimal_places=0, default=0)
    out_octets = models.DecimalField(max_digits=20, decimal_places=0, default=0)
    speed_mbps = models.PositiveIntegerField(default=0)
    sampled_at = models.DateTimeField()

    class Meta:
        ordering = ["sampled_at"]
        indexes = [
            models.Index(fields=["device", "if_index", "sampled_at"]),
            models.Index(fields=["vm", "if_index", "sampled_at"]),
            # The retention prune walks the oldest rows.
            models.Index(fields=["sampled_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.device_id or self.vm_id}/{self.if_index} @ {self.sampled_at:%H:%M}"


# ─── Certificate inventory ────────────────────────────────────────────────


# Markers for every PEM/OpenSSH private-key envelope. A certificate inventory
# stores public data only; these exist so the rule is enforced, not just stated.
_PRIVATE_KEY_MARKERS = (
    "PRIVATE KEY-----",
    "BEGIN OPENSSH PRIVATE KEY",
    "BEGIN PGP PRIVATE KEY",
    "BEGIN SSH2 ENCRYPTED PRIVATE KEY",
)


def contains_private_key_material(value) -> bool:
    """Whether ``value`` (a string, or a list/dict of them) looks like a key."""
    if isinstance(value, str):
        upper = value.upper()
        return any(marker in upper for marker in _PRIVATE_KEY_MARKERS)
    if isinstance(value, (list, tuple)):
        return any(contains_private_key_material(v) for v in value)
    if isinstance(value, dict):
        return any(
            contains_private_key_material(k) or contains_private_key_material(v)
            for k, v in value.items()
        )
    return False


class PublicKeyAlgorithm(models.TextChoices):
    RSA = "rsa", "RSA"
    EC = "ec", "ECDSA"
    ED25519 = "ed25519", "Ed25519"
    ED448 = "ed448", "Ed448"
    DSA = "dsa", "DSA"
    UNKNOWN = "unknown", "Unknown"


class Certificate(TimestampedModel):
    """One observed X.509 certificate - **public data only**.

    Every field here is a value the server broadcasts to every client that
    completes a handshake: subject, issuer, SANs, serial, fingerprint, validity
    window, key algorithm/size, signature algorithm. That is what makes a
    certificate inventory safe by construction where a credential store was not.

    **A private key is never stored, requested, or accepted.** There is
    deliberately no PEM/blob/notes/custom-fields column that could hold one:
    a field that *could* carry key material is the design error, so none exists.
    :meth:`save` additionally scans what it is about to write and refuses key
    material outright, whatever the write path (collector, shell, future import).

    Identity is the **SHA-256 fingerprint of the DER**, scoped to the tenant:

    * The same certificate served by ten endpoints is **one row**, not ten -
      the fingerprint is over the exact bytes, so equality is exact.
    * Uniqueness is ``(tenant, fingerprint_sha256)`` rather than a global
      unique fingerprint: tenant isolation is a hard boundary, so two tenants
      that legitimately observe the same public certificate each own their own
      row, and one tenant can never read or delete another's.
    * **Renewal creates a new row.** A renewed certificate has a new validity
      window (and usually a new serial and key), so different DER, so a
      different fingerprint. The previous row is never overwritten or deleted -
      it stays as history, which is what makes "what were we serving when that
      outage happened?" answerable.

    Everything stored here is **intrinsic** - a property of those exact DER
    bytes, so it cannot legitimately change while the fingerprint stays the
    same. Facts that depend on *where* the certificate was seen (how deep in
    the presented chain, whether that chain verified) belong to
    :class:`CertificateBinding`, because the same certificate can sit at depth 1
    on one host and be absent from another host's chain entirely.

    ``last_seen`` is the one deliberate exception: it is the roll-up across
    every binding - "is this certificate still in service *anywhere*?" - and it
    is refreshed on observation, never used to derive validity.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="certificates"
    )

    fingerprint_sha256 = models.CharField(
        max_length=64,
        help_text="SHA-256 of the DER encoding, lowercase hex. The identity of "
        "the certificate - the same cert seen anywhere is this same row.",
    )
    subject = models.CharField(max_length=1024, blank=True, default="")
    subject_cn = models.CharField(max_length=255, blank=True, default="")
    issuer = models.CharField(max_length=1024, blank=True, default="")
    issuer_cn = models.CharField(max_length=255, blank=True, default="")
    serial = models.CharField(
        max_length=128, blank=True, default="",
        help_text="Certificate serial number, lowercase hex.",
    )
    san_dns = models.JSONField(
        default=list, blank=True,
        help_text="dNSName subject alternative names, e.g. "
        '["example.com", "*.example.com"].',
    )
    san_ip = models.JSONField(
        default=list, blank=True,
        help_text="iPAddress subject alternative names, as strings.",
    )
    not_before = models.DateTimeField()
    not_after = models.DateTimeField(db_index=True)
    public_key_algorithm = models.CharField(
        max_length=16,
        choices=PublicKeyAlgorithm.choices,
        default=PublicKeyAlgorithm.UNKNOWN,
    )
    public_key_bits = models.PositiveIntegerField(null=True, blank=True)
    signature_algorithm = models.CharField(max_length=64, blank=True, default="")
    self_signed = models.BooleanField(default=False)

    # ─── CA modelling: is this a CA, and how it links to its issuer ───────
    # All still public DER facts. ``is_ca`` = basicConstraints CA:TRUE.
    # ``subject_key_id`` / ``authority_key_id`` are the RFC 5280 key
    # identifiers; a leaf's AKI equals its issuer's SKI, which is how the chain
    # graph is built without trusting DN strings. ``issuer_certificate`` is the
    # resolved parent in *this tenant's* inventory (nullable - the issuer may
    # not be known yet), letting the UI walk leaf → intermediate → root.
    is_ca = models.BooleanField(default=False, db_index=True)
    subject_key_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    authority_key_id = models.CharField(max_length=128, blank=True, default="")
    issuer_certificate = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="issued_certificates",
        help_text="The parent CA certificate in this tenant's inventory, if known.",
    )

    last_seen = models.DateTimeField(
        null=True, blank=True,
        help_text="Most recent observation. ``created_at`` is the first.",
    )

    # ─── Origin: observed on the wire, declared by a human, or both ───────
    # The fingerprint is the identity, so a certificate that was uploaded and is
    # later served (or vice-versa) is the *same row* - these two flags record
    # that convergence rather than duplicating it. "The cert I declared is the
    # one being served" is then simply ``uploaded and observed`` on one row.
    observed = models.BooleanField(
        default=False,
        help_text="Seen being served by a TLS endpoint (the collector wrote it).",
    )
    uploaded = models.BooleanField(
        default=False,
        help_text="Declared by an operator via the upload API (public PEM stored).",
    )
    # The public certificate PEM, stored **only** for uploaded certs. A public
    # X.509 certificate is broadcast to every client, so it is not a secret; a
    # private key is, and the upload path + save() guard both refuse one.
    pem = models.TextField(
        blank=True, default="",
        help_text="Public certificate PEM (uploaded certs only). Never a key.",
    )
    # Authored metadata - editable for any row, meaningful for uploaded ones.
    # The intrinsic facts (subject/issuer/serial/fingerprint/validity/key) are
    # never editable: they come from the DER bytes the fingerprint covers.
    name = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Operator-chosen label for this certificate.",
    )
    notes = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["not_after", "subject_cn"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "fingerprint_sha256"],
                name="uniq_certificate_tenant_fingerprint",
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "not_after"]),
            models.Index(fields=["tenant", "subject_cn"]),
        ]

    def __str__(self) -> str:
        return f"{self.subject_cn or self.subject or self.fingerprint_sha256[:16]}"

    @property
    def origin(self) -> str:
        """How this row came to exist: ``observed``, ``uploaded``, ``both`` (the
        declared cert is the one being served), or ``unknown`` (neither flag -
        shouldn't happen for a persisted row)."""
        if self.uploaded and self.observed:
            return "both"
        if self.uploaded:
            return "uploaded"
        if self.observed:
            return "observed"
        return "unknown"

    @property
    def is_expired(self) -> bool:
        return self.not_after <= timezone.now()

    @property
    def days_until_expiry(self) -> float:
        return round((self.not_after - timezone.now()).total_seconds() / 86400, 2)

    def _assert_public_only(self) -> None:
        """Refuse to persist anything that looks like private key material.

        Belt and braces on top of "there is no field for it": the guarantee is
        that no write path - collector, management command, shell, a future
        import - can smuggle a key into a certificate row.
        """
        from django.core.exceptions import ValidationError

        for field in self._meta.fields:
            if contains_private_key_material(getattr(self, field.attname, None)):
                raise ValidationError({
                    field.name: "Private key material must never be stored on a "
                    "certificate. Certificates hold public data only."
                })

    def save(self, *args, **kwargs):
        self._assert_public_only()
        return super().save(*args, **kwargs)


def certificate_endpoint_key(target_ip_id, port: int, server_name: str) -> str:
    """The stable identity of a TLS **endpoint**: ``(IP, port, SNI)``.

    Deliberately *not* the certificate. A renewal replaces the certificate on an
    endpoint but the endpoint is the same thing it was yesterday, so anything
    that must survive a renewal - an expiry alert above all - has to key off
    this, not off a :class:`Certificate` row.

    The SNI is hashed rather than embedded so the key stays inside the
    ``Alert.dedup_key`` length budget for any hostname; the readable value is
    always available on the binding itself.
    """
    digest = hashlib.blake2s(
        (server_name or "").strip().lower().encode("utf-8"), digest_size=8
    ).hexdigest()
    return f"{target_ip_id}:{int(port)}:{digest}"


class CertificateBinding(TimestampedModel):
    """One endpoint served one certificate - the row that makes the inventory
    answer *what breaks when it expires*.

    A :class:`Certificate` alone is a floating fact. The binding joins it to the
    endpoint that presented it, so a wildcard certificate on twelve hosts is
    **one certificate row and twelve bindings** - which is the whole reason the
    fingerprint, not the hostname, is the certificate's identity.

    **The anchor is (IPAddress, port, server name).** That is exactly what the
    collector dialled and what the check engine already targets, so every
    observation can produce one; an ``api.Service`` anchor would have silently
    dropped every endpoint nobody had happened to author a Service row for.

    **Per-endpoint facts live here, not on the certificate.** ``chain_depth``
    and ``chain_verified`` describe *this handshake*: the same intermediate is
    depth 1 where the server sends a full chain and missing where it doesn't,
    and a certificate can verify from one endpoint and fail from another. On the
    certificate they would have been the last writer's opinion.

    **Bindings are never deleted when an endpoint stops serving a certificate.**
    A stale ``last_seen`` is the signal; deleting the row would destroy the
    answer to "what *used* to serve this?".
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="certificate_bindings"
    )
    certificate = models.ForeignKey(
        Certificate, on_delete=models.CASCADE, related_name="bindings"
    )
    target_ip = models.ForeignKey(
        "api.IPAddress", on_delete=models.CASCADE, related_name="certificate_bindings"
    )
    port = models.PositiveIntegerField(default=443)
    server_name = models.CharField(
        max_length=255, blank=True, default="",
        help_text="The SNI / hostname requested when the certificate was read. "
        "Part of the endpoint's identity: one IP:port can legitimately serve a "
        "different certificate per name.",
    )
    endpoint_key = models.CharField(
        max_length=80, db_index=True,
        help_text="Denormalised (IP, port, SNI) identity - stable across "
        "renewals, which is what expiry alerts are keyed on.",
    )

    chain_depth = models.PositiveSmallIntegerField(
        default=0,
        help_text="Position in the chain *this endpoint* presented - 0 is the "
        "end-entity (leaf) certificate, 1 its issuer, and so on.",
    )
    chain_verified = models.BooleanField(
        null=True, blank=True,
        help_text="Did the chain *this endpoint* presented validate against the "
        "trust store? NULL = not known. Recorded, never enforced.",
    )

    first_seen = models.DateTimeField(
        help_text="First time this endpoint was observed serving this certificate."
    )
    last_seen = models.DateTimeField(
        db_index=True,
        help_text="Most recent observation. Going stale - not being deleted - is "
        "how an endpoint that stopped serving this certificate is recorded.",
    )

    class Meta:
        ordering = ["-last_seen"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "certificate", "target_ip", "port", "server_name"],
                name="uniq_certificate_binding_endpoint",
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "endpoint_key", "-last_seen"]),
            models.Index(fields=["certificate", "-last_seen"]),
            models.Index(fields=["tenant", "chain_depth", "-last_seen"]),
        ]

    def __str__(self) -> str:
        return f"{self.target_ip_id}:{self.port} → {self.certificate_id}"

    @property
    def endpoint_label(self) -> str:
        """Human-readable endpoint, e.g. ``192.0.2.10:443 (www.example.com)``."""
        base = f"{self.target_ip.ip_address}:{self.port}"
        return f"{base} ({self.server_name})" if self.server_name else base

    def _assert_single_tenant(self) -> None:
        """A binding may never join objects from two tenants.

        The queryset filters already hide cross-tenant rows; this is the write
        side of the same boundary, on the only path that creates bindings.
        """
        from django.core.exceptions import ValidationError

        if self.certificate.tenant_id != self.tenant_id:
            raise ValidationError({
                "certificate": "A binding may not join a certificate from "
                "another tenant."
            })
        if self.target_ip.tenant_id != self.tenant_id:
            raise ValidationError({
                "target_ip": "A binding may not join an IP address from "
                "another tenant."
            })

    def save(self, *args, **kwargs):
        self._assert_single_tenant()
        if not self.endpoint_key:
            self.endpoint_key = certificate_endpoint_key(
                self.target_ip_id, self.port, self.server_name
            )
        return super().save(*args, **kwargs)


class SSHHostKey(TimestampedModel):
    """An SSH host key a device presents on port 22 - **public key only**.

    A device's host key is its cryptographic identity to every SSH client.
    Recording the expected key and comparing it to what's actually presented
    catches key rotation, reinstalls, and - the security case - a MITM. Same
    observe → source-of-truth → drift shape as :class:`Certificate`, scoped to a
    device rather than a freely-assigned endpoint.

    **A private key is never stored, requested, or accepted** - there is no
    field for one and :meth:`save` refuses key material outright.

    Identity is the OpenSSH ``SHA256:…`` fingerprint, scoped to the **device**,
    so an uploaded key later observed on the wire is the **same row** (the
    ``observed`` / ``uploaded`` flags record that convergence), while two devices
    that happen to share a key (cloned/templated VMs that didn't regenerate it)
    each keep their own row. During rotation the old and new keys coexist as
    separate rows, which is what makes the mismatch visible.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="ssh_host_keys"
    )
    #: The host presenting it: a device, a VM (#451) or a lone address. Exactly one.
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="ssh_host_keys",
        null=True, blank=True,
    )
    virtual_machine = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.CASCADE, related_name="ssh_host_keys",
        null=True, blank=True,
    )
    #: Or an address that belongs to neither, for the SSH checks on it.
    ip_address = models.ForeignKey(
        "api.IPAddress", on_delete=models.CASCADE, related_name="ssh_host_keys",
        null=True, blank=True,
    )
    key_type = models.CharField(
        max_length=64,
        help_text="OpenSSH algorithm name, e.g. ssh-ed25519, ssh-rsa, "
        "ecdsa-sha2-nistp256.",
    )
    public_key = models.TextField(
        help_text="The base64 public-key blob (the middle field of an OpenSSH "
        "line). Public data only - never a private key.",
    )
    fingerprint_sha256 = models.CharField(
        max_length=64,
        help_text="OpenSSH SHA256:… fingerprint. The identity of the key - the "
        "same key seen anywhere is this same row.",
    )
    comment = models.CharField(max_length=255, blank=True, default="")
    bits = models.PositiveIntegerField(null=True, blank=True)
    observed = models.BooleanField(
        default=False,
        help_text="Seen being presented by the device (the collector wrote it).",
    )
    uploaded = models.BooleanField(
        default=False,
        help_text="Declared by an operator as the expected host key.",
    )
    first_seen = models.DateTimeField(null=True, blank=True)
    last_seen = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "device", "fingerprint_sha256"],
                name="uniq_ssh_host_key_device_fp",
            ),
            models.UniqueConstraint(
                fields=["tenant", "virtual_machine", "fingerprint_sha256"],
                condition=models.Q(virtual_machine__isnull=False),
                name="uniq_ssh_host_key_vm_fp",
            ),
            models.UniqueConstraint(
                fields=["tenant", "ip_address", "fingerprint_sha256"],
                condition=models.Q(ip_address__isnull=False),
                name="uniq_ssh_host_key_ip_fp",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(device__isnull=False, virtual_machine__isnull=True,
                             ip_address__isnull=True)
                    | models.Q(device__isnull=True, virtual_machine__isnull=False,
                               ip_address__isnull=True)
                    | models.Q(device__isnull=True, virtual_machine__isnull=True,
                               ip_address__isnull=False)
                ),
                name="ssh_host_key_one_host",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "device"]),
            models.Index(fields=["device", "key_type"]),
        ]
        ordering = ["device_id", "key_type"]

    def __str__(self) -> str:
        return f"{self.key_type} {self.fingerprint_sha256}"

    @property
    def host(self):
        """The device, virtual machine or address it belongs to."""
        return self.device or self.virtual_machine or self.ip_address

    @property
    def origin(self) -> str:
        if self.observed and self.uploaded:
            return "both"
        return "uploaded" if self.uploaded else "observed"

    def _assert_public_only(self) -> None:
        from django.core.exceptions import ValidationError

        for field in self._meta.fields:
            if contains_private_key_material(getattr(self, field.attname, None)):
                raise ValidationError({
                    field.name: "Private key material must never be stored on a "
                    "host key. Only the public key is held."
                })

    def save(self, *args, **kwargs):
        self._assert_public_only()
        return super().save(*args, **kwargs)


class HostKeyAcceptance(models.Model):
    """One place an :class:`SSHHostKey` was accepted for: the address and port
    the machine was reached at then. A kept login goes nowhere else
    (:mod:`monitoring.host_key_trust`)."""

    key = models.ForeignKey(SSHHostKey, on_delete=models.CASCADE, related_name="acceptances")
    address = models.GenericIPAddressField()
    port = models.PositiveIntegerField(default=22)
    #: Taken over from before 0.22 for SSH checks that were signing in with it;
    #: nobody accepted it for the logins of the machine.
    checks_only = models.BooleanField(default=False)
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name="+")
    accepted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key", "address", "port"],
                                    name="uniq_host_key_acceptance"),
        ]

    def __str__(self) -> str:
        return f"{self.address} port {self.port}"


class DeviceCredential(TimestampedModel):
    """A named login for a device that points at an **externally-authored**
    secret - Danbyte stores only a *reference*, never the secret value.

    The credential records *how* to connect (kind, username, port, scheme) and
    *where the secret lives* (``secret_provider`` + ``secret_path``), so the
    later Connect / reveal flows can fetch the password or key from the operator's
    secret store at use-time. There is deliberately **no field for the secret
    itself**: the value lives in the ``local`` (``StoredSecret``) or ``vault``
    store under ``secret_path`` and is only ever read by :meth:`resolve_secret`,
    which the ``reveal`` action (and, later, Connect) call - never list/detail
    serialization.
    """

    class Kind(models.TextChoices):
        SSH_PASSWORD = "ssh_password", "SSH password"
        SSH_KEY = "ssh_key", "SSH key"
        HTTPS_LOGIN = "https_login", "HTTPS login"
        #: ``DOMAIN\user`` and a password; what PRTG's WMI sensors use.
        WINDOWS_LOGIN = "windows_login", "Windows login"
        #: ``user@realm!tokenid`` and the token secret as the password.
        PROXMOX = "proxmox", "Proxmox API token"
        VMWARE = "vmware", "VMware login"
        #: A client certificate and its private key (PEM) for WinRM over
        #: HTTPS; discovery's third transport (#451). The secret holds
        #: ``certificate``, ``private_key`` and an optional ``passphrase``.
        WINRM_CERT = "winrm_cert", "WinRM certificate"

    class Provider(models.TextChoices):
        LOCAL = "local", "Local"
        VAULT = "vault", "Vault"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="device_credentials"
    )
    #: The host it logs in to: a device, or (#451 decision 6) a VM.
    #: Exactly one of the two.
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="credentials",
        null=True, blank=True,
    )
    virtual_machine = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.CASCADE, related_name="credentials",
        null=True, blank=True,
    )
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    username = models.CharField(max_length=255, blank=True, default="")
    port = models.PositiveIntegerField(null=True, blank=True)
    scheme = models.CharField(
        max_length=8, blank=True, default="",
        help_text="For https_login: http or https. Ignored for SSH kinds.",
    )
    secret_provider = models.CharField(
        max_length=8, choices=Provider.choices, blank=True, default="",
        help_text="Which secret store holds the value. For a managed credential "
        "this is stamped with the active provider at write-time.",
    )
    secret_managed = models.BooleanField(
        default=True,
        help_text="True: Danbyte stores the secret in the active store under its "
        "own namespace (the operator types the value once). False: the operator "
        "references an existing external path they manage themselves.",
    )
    secret_path = models.CharField(
        max_length=200, blank=True, default="",
        help_text="For a managed credential, the auto-assigned ref Danbyte wrote "
        "to. For an external credential, the operator-managed path to read. The "
        "secret value itself is never stored on this row.",
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "device", "name"],
                name="uniq_device_credential_tenant_device_name",
            ),
            models.UniqueConstraint(
                fields=["tenant", "virtual_machine", "name"],
                condition=models.Q(virtual_machine__isnull=False),
                name="uniq_device_credential_tenant_vm_name",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(device__isnull=False, virtual_machine__isnull=True)
                    | models.Q(device__isnull=True, virtual_machine__isnull=False)
                ),
                name="device_credential_one_host",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "device"])]

    #: The folder a managed credential's secret is filed under, per tenant.
    MANAGED_REF_PREFIX = "device-credentials"

    def __str__(self) -> str:
        return self.name

    def managed_secret_ref(self) -> str:
        """The ref a managed credential's secret lives at - derived from the
        row, never taken from a client (#315)."""
        return f"{self.MANAGED_REF_PREFIX}/{self.id}"

    def resolve_secret(self) -> dict:
        """Fetch the referenced secret at use-time, from the store stamped on
        the row while it is configured, else the active one (#511).

        Fail-closed: raises :class:`SecretStoreDisabled` when no store is
        enabled, :class:`SecretPathError` when ``secret_path`` is malformed or
        an external path reaches into a managed namespace, and
        :class:`SecretStoreError` when the store is reachable but nothing lives
        at ``secret_path``. Only the ``reveal`` action (and, later, Connect)
        call this - never list/detail serialization."""
        from .secret_store import (
            SecretStoreError,
            read_external,
            read_managed,
            require_secret_store,
        )

        require_secret_store()
        if not self.secret_path:
            raise SecretStoreError("No secret has been stored for this credential.")
        # Managed: our own {tenant}/{ref} namespace (get), the store refusing a
        # ref that could leave it. External: the operator's own path
        # (get_at_path), checked against every tenant's managed namespace of
        # each store it is read from.
        if self.secret_managed:
            value = read_managed(self.secret_provider, self.tenant_id, self.secret_path)
        else:
            value = read_external(self.secret_provider, self.tenant_id, self.secret_path)
        if value is None:
            raise SecretStoreError(
                f"No secret found at '{self.secret_path}' in the configured store."
            )
        return value

    def store_managed_secret(self, value: dict) -> None:
        """Write a managed credential's secret into the active store under its
        derived ref (``device-credentials/<id>``), stamping the provider. The
        ref is always re-derived here: a path on the row, however it got
        there, never decides where a managed secret is written (#315). Only
        for managed credentials; external ones reference a path instead. A
        copy left in the store it was stamped with before goes (#511)."""
        from .secret_store import write_managed

        ref = self.managed_secret_ref()
        before = self.secret_provider if self.secret_path == ref else ""
        self.secret_provider = write_managed(before, self.tenant_id, ref, value or {})
        self.secret_path = ref


class SharedCredential(TimestampedModel):
    """A login shared by many hosts, chosen by scope rather than attached to
    one host - "the ops account on every Linux VM at HQ".

    The secret is held exactly as a :class:`DeviceCredential`'s: only a
    reference (``secret_provider`` + ``secret_path``) is on the row, the value
    lives in the local ``StoredSecret`` store or Vault, and it is read only by
    :meth:`resolve_secret` at use time. Same write-only API fields, same
    ``reveal`` verb, same managed/external rules.

    Scope: a host matches when the set is enabled, applies to its kind
    (devices, VMs), and for every dimension that names something (roles,
    device types, platforms, sites, tags) the host has one of the named
    values. With every dimension empty nothing matches unless ``all_hosts``
    is set - never implicitly. Which set wins for a host:
    ``monitoring.credentials`` (lowest ``weight``, then the most specific
    scope, then the name). Audited; tenant-scoped; its own RBAC type."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="shared_credentials"
    )
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=16, choices=DeviceCredential.Kind.choices)
    username = models.CharField(max_length=255, blank=True, default="")
    port = models.PositiveIntegerField(null=True, blank=True)
    secret_provider = models.CharField(
        max_length=8, choices=DeviceCredential.Provider.choices, blank=True, default="")
    secret_managed = models.BooleanField(default=True)
    secret_path = models.CharField(max_length=200, blank=True, default="")
    description = models.TextField(blank=True, default="")
    enabled = models.BooleanField(default=True)
    #: Lower is tried first.
    weight = models.PositiveIntegerField(default=100)
    #: A refused login may go on to the next matching credential. Off by
    #: default: trying several passwords against one account can lock it.
    fall_through = models.BooleanField(default=False)
    applies_to_devices = models.BooleanField(default=True)
    applies_to_vms = models.BooleanField(default=True)
    #: Match every host of the kinds above. Never implied by an empty scope.
    all_hosts = models.BooleanField(default=False)
    roles = models.ManyToManyField("api.DeviceRole", blank=True, related_name="+")
    device_types = models.ManyToManyField("api.DeviceType", blank=True, related_name="+")
    platforms = models.ManyToManyField("api.Platform", blank=True, related_name="+")
    sites = models.ManyToManyField("api.Site", blank=True, related_name="+")
    tags = models.ManyToManyField("core.Tag", blank=True, related_name="+")
    #: Hosts named one by one (Set login on a list). They match besides the
    #: scope above, whatever it says.
    devices = models.ManyToManyField("api.Device", blank=True, related_name="+")
    virtual_machines = models.ManyToManyField("api.VirtualMachine", blank=True,
                                              related_name="+")

    MANAGED_REF_PREFIX = "shared-credentials"

    class Meta:
        ordering = ["weight", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"],
                                    name="uniq_shared_credential_tenant_name"),
        ]

    def __str__(self) -> str:
        return self.name

    def managed_secret_ref(self) -> str:
        return f"{self.MANAGED_REF_PREFIX}/{self.id}"

    # The secret handling is DeviceCredential's, line for line: both read
    # only tenant_id, secret_managed, secret_path and secret_provider.
    resolve_secret = DeviceCredential.resolve_secret
    store_managed_secret = DeviceCredential.store_managed_secret


class SharedLoginUse(models.Model):
    """When a shared login last signed in to a host, and how often. Written by the
    terminal and by Discovery (``monitoring.shared_login_hosts.used``). Who it was is on
    the host's own change log."""

    login = models.ForeignKey(SharedCredential, on_delete=models.CASCADE, related_name="uses")
    device = models.ForeignKey("api.Device", on_delete=models.CASCADE, null=True, blank=True,
                               related_name="+")
    virtual_machine = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    last_used_at = models.DateTimeField()
    times = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["login", "device", "virtual_machine"],
                                    name="uniq_shared_login_use", nulls_distinct=False),
        ]

    def __str__(self) -> str:
        return f"{self.login_id} on {self.device_id or self.virtual_machine_id}"


class PersonalLogin(TimestampedModel):
    """A login that belongs to one person: their directory admin account, their
    own SSH key. They pick it in Connect; nobody else uses or reads it, an
    administrator and a superuser included.

    Everything that touches the secret is in :mod:`monitoring.personal_logins`,
    nothing here: the row says how it is sealed and where it is filed. It is
    deliberately no RBAC object type and has no viewset on a router, so no
    grant, search, export, import, template or change set reaches it, and the
    relations have no reverse name to walk back along. One per person and
    tenant: a login saved in one tenant does not exist in another.
    """

    class Kind(models.TextChoices):
        SSH_PASSWORD = "ssh_password", "Password"
        SSH_KEY = "ssh_key", "SSH key"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="+")
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    username = models.CharField(max_length=255)
    port = models.PositiveIntegerField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True, default="")
    #: Where the sealed value is filed: ``personal-logins/<a new id>`` for every
    #: value, so a replaced one can be removed whole from any store.
    secret_ref = models.CharField(max_length=200, blank=True, default="")
    secret_provider = models.CharField(max_length=8, blank=True, default="")
    #: The key this row's value is sealed with, new for every value.
    row_key = EncryptedJSONField(default=dict, blank=True)
    secret_set_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    #: Set when somebody else gave the account a new password or identity:
    #: the login can't be used or shown until its owner types it again.
    locked_at = models.DateTimeField(null=True, blank=True)
    #: Offered first on machines at these sites, of these roles and types, with
    #: these tags.
    default_sites = models.ManyToManyField("api.Site", blank=True, related_name="+")
    default_roles = models.ManyToManyField("api.DeviceRole", blank=True, related_name="+")
    default_tags = models.ManyToManyField("core.Tag", blank=True, related_name="+")
    default_device_types = models.ManyToManyField("api.DeviceType", blank=True, related_name="+")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "tenant", "name"],
                                    name="uniq_personal_login_owner_tenant_name"),
        ]

    def __str__(self) -> str:
        return self.name


class TrustedHost(models.Model):
    """A person let a login of their own go to one machine: this address with
    this host key. Asked once for each address the machine is reached at; asked
    again when the key there is another one.

    ``login`` is None for a login typed into the dialog and not kept."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="+")
    login = models.ForeignKey(PersonalLogin, on_delete=models.CASCADE, null=True, blank=True,
                              related_name="+")
    device = models.ForeignKey("api.Device", on_delete=models.CASCADE, null=True, blank=True,
                               related_name="+")
    virtual_machine = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    address = models.GenericIPAddressField()
    port = models.PositiveIntegerField()
    fingerprint = models.CharField(max_length=128)
    trusted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "login", "device", "virtual_machine", "address"],
                nulls_distinct=False, name="uniq_trusted_host_owner_login_addr"),
        ]

    def __str__(self) -> str:
        return f"{self.address} {self.fingerprint}"


class LoginChoice(models.Model):
    """The login a person last connected to a machine with, offered first."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="+")
    device = models.ForeignKey("api.Device", on_delete=models.CASCADE, null=True, blank=True,
                               related_name="+")
    virtual_machine = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    #: ``personal:<id>``, ``device:<id>``, ``shared:<id>`` or ``typed``.
    choice = models.CharField(max_length=60)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "device", "virtual_machine"], nulls_distinct=False,
                name="uniq_login_choice_owner_host"),
        ]

    def __str__(self) -> str:
        return self.choice


class LoginPick(models.Model):
    """A login of one's own picked for one machine, offered first there. It
    sends nothing and grants nothing: using the login asks as it always does.
    One per person and machine. Theirs alone, like the login: no reverse name,
    in no answer but their own."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="+")
    login = models.ForeignKey(PersonalLogin, on_delete=models.CASCADE, related_name="+")
    device = models.ForeignKey("api.Device", on_delete=models.CASCADE, null=True, blank=True,
                               related_name="+")
    virtual_machine = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.CASCADE, null=True, blank=True, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "device", "virtual_machine"], nulls_distinct=False,
                name="uniq_login_pick_owner_host"),
            models.CheckConstraint(
                condition=models.Q(device__isnull=True) ^ models.Q(virtual_machine__isnull=True),
                name="login_pick_one_host"),
        ]

    def __str__(self) -> str:
        return str(self.login_id)


class ConnectProtocol(TimestampedModel):
    """A user-defined way to *reach* a device - a launch template a Connect menu
    turns into a URL the operator's browser hands to the OS.

    Danbyte does not hard-code a fixed set of access methods. An operator defines
    their own (``ssh://``, ``telnet://``, ``rdp://``, ``https://``, or any custom
    scheme they have registered as an OS protocol handler), so the same device
    can offer a native SSH client, a web UI, an RDP session, etc. The template is
    a plain string with ``{placeholders}`` - ``{host}``, ``{username}``,
    ``{port}``, ``{name}`` - filled from the device (and an optionally chosen
    credential's username) **client-side** at launch. No secret is ever part of
    the template or the produced URL; the value stays server-side and is only
    reachable through :meth:`DeviceCredential.resolve_secret`.

    Tenant-scoped catalog: each tenant curates its own protocols, editable and
    removable, so this is a customizable catalog rather than a fixed enum.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="connect_protocols"
    )
    name = models.CharField(max_length=80)
    url_template = models.CharField(
        max_length=500,
        help_text="Launch URL with {placeholders}: {host}, {username}, {port}, "
        "{name}. E.g. ssh://{username}@{host} or telnet://{host}:{port}. The "
        "browser hands the resulting URL to the OS protocol handler.",
    )
    icon = models.CharField(
        max_length=32, blank=True, default="",
        help_text="Optional Lucide icon name for the menu entry.",
    )
    default_port = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Substituted for {port} when the device has no explicit port.",
    )
    weight = models.PositiveSmallIntegerField(
        default=1000, help_text="Lower sorts first in the Connect menu."
    )
    enabled = models.BooleanField(default=True)
    description = models.TextField(blank=True, default="")
    # Optional targeting: restrict which devices offer this protocol. Empty =
    # every device. A device matches when its device_type is in `device_types`
    # (if any are set) OR its role is in `roles` (if any are set) - a union, so a
    # protocol can target a set of types plus a set of roles. Untargeted
    # protocols always show.
    device_types = models.ManyToManyField(
        "api.DeviceType", blank=True, related_name="connect_protocols"
    )
    roles = models.ManyToManyField(
        "api.DeviceRole", blank=True, related_name="connect_protocols"
    )

    class Meta:
        ordering = ["weight", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"],
                name="uniq_connect_protocol_tenant_name",
            )
        ]
        indexes = [models.Index(fields=["tenant", "enabled"])]

    def __str__(self) -> str:
        return self.name


class CertificateAssignment(TimestampedModel):
    """Intent: *this certificate should be presented by that object* - the
    source-of-truth half a drift check compares against.

    A generic reference (``object_type`` label + ``object_id``) rather than typed
    FKs, mirroring :class:`api.ContactAssignment`: a certificate can be declared
    on a device, an IP address, a virtual machine or a service without a column
    per kind, and the generic ref is the established "attach X to anything" shape.
    Because the reference is by label, this model needs no import of the ``api``
    models it points at - tenant isolation of the target is enforced in the
    viewset, exactly as ``ContactAssignment`` does.

    One certificate can be assigned to many objects (a wildcard on every host it
    covers); one object can carry several certificates (a device running several
    services). Uniqueness is therefore on the *triple* ``(certificate,
    object_type, object_id)`` - declaring the same certificate on the same object
    twice is the only thing forbidden.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="certificate_assignments"
    )
    certificate = models.ForeignKey(
        Certificate, on_delete=models.CASCADE, related_name="assignments"
    )
    object_type = models.CharField(
        max_length=64,
        help_text="e.g. api.device, api.ipaddress, api.virtualmachine, api.service.",
    )
    object_id = models.CharField(max_length=64)
    notes = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["object_type", "object_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["certificate", "object_type", "object_id"],
                name="uniq_certificate_assignment",
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "object_type", "object_id"]),
            models.Index(fields=["certificate"]),
        ]

    def __str__(self) -> str:
        return f"{self.certificate_id} → {self.object_type} {self.object_id}"

    def _assert_single_tenant(self) -> None:
        """An assignment may never join a certificate from another tenant.

        The target object's tenancy is validated in the viewset (it lives in the
        ``api`` app and is resolved by label); this covers the one FK we own.
        """
        from django.core.exceptions import ValidationError

        if self.certificate_id and self.certificate.tenant_id != self.tenant_id:
            raise ValidationError({
                "certificate": "An assignment may not reference a certificate "
                "from another tenant."
            })

    def save(self, *args, **kwargs):
        self._assert_single_tenant()
        return super().save(*args, **kwargs)


class StoredSecret(TimestampedModel):
    """A named secret in the **local** secret store, encrypted at rest.

    The store CSR/ACME use to stash private-key material under an opaque ``ref``
    so nothing else in the app holds the secret itself - only the reference. This
    is the ``local`` provider's backing table; the ``vault`` provider keeps the
    same values in an external Vault/OpenBao and this table stays empty. There is
    deliberately **no serializer, viewset, or audit registration** - a stored
    secret is never returned over the API or written to the change log.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="stored_secrets"
    )
    ref = models.CharField(
        max_length=200,
        help_text="Opaque reference the owning feature uses to fetch this secret.",
    )
    value = EncryptedJSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "ref"], name="uniq_stored_secret_tenant_ref"
            )
        ]

    def __str__(self) -> str:
        return f"secret:{self.ref}"


class CertificateRequest(TimestampedModel):
    """An operator's request for a new certificate - a CSR and its key.

    Danbyte generates the key pair and the CSR; the **public** CSR is stored on
    this row (a CSR is not secret), while the **private key** goes to the opt-in
    secret store under ``key_ref`` - never a column here, and never returned
    except to the operator who made the request. The request is a small state
    machine: ``generated`` (CSR ready to hand to a CA) → ``issued`` (the signed
    certificate came back and is linked) → or ``cancelled``.
    """

    class KeySpec(models.TextChoices):
        RSA_2048 = "rsa-2048", "RSA 2048"
        RSA_3072 = "rsa-3072", "RSA 3072"
        RSA_4096 = "rsa-4096", "RSA 4096"
        EC_P256 = "ec-p256", "ECDSA P-256"
        EC_P384 = "ec-p384", "ECDSA P-384"
        ED25519 = "ed25519", "Ed25519"

    class Status(models.TextChoices):
        GENERATED = "generated", "Generated"
        ISSUED = "issued", "Issued"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="certificate_requests"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="certificate_requests",
    )

    # ─── subject (DN) - only common_name is required ──────────────────────
    common_name = models.CharField(max_length=255)
    organization = models.CharField(max_length=255, blank=True, default="")
    organizational_unit = models.CharField(max_length=255, blank=True, default="")
    country = models.CharField(max_length=2, blank=True, default="")
    state = models.CharField(max_length=128, blank=True, default="")
    locality = models.CharField(max_length=128, blank=True, default="")
    # ─── subjectAltName ───────────────────────────────────────────────────
    san_dns = models.JSONField(default=list, blank=True)
    san_ip = models.JSONField(default=list, blank=True)

    key_spec = models.CharField(
        max_length=16, choices=KeySpec.choices, default=KeySpec.RSA_2048
    )
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.GENERATED, db_index=True
    )
    # The public CSR PEM (safe to store). The private key lives in the secret
    # store at ``key_ref``, never on this row.
    csr_pem = models.TextField(blank=True, default="")
    key_ref = models.CharField(max_length=200, blank=True, default="")
    #: The store the key was written to; it is read from there (#511).
    #: Blank on keys written before 0.20: read from the active store first.
    key_provider = models.CharField(max_length=32, blank=True, default="", db_default="")
    issued_certificate = models.ForeignKey(
        "Certificate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="certificate_requests",
    )
    notes = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status"])]

    def __str__(self) -> str:
        return f"CSR {self.common_name} ({self.status})"


class Issuer(TimestampedModel):
    """An external certificate authority Danbyte can request from - an ACME
    directory (public like Let's Encrypt, or internal like step-ca).

    The account **private key** lives in the secret store at ``account_ref``,
    never on this row; the EAB HMAC (a credential) is encrypted in ``secrets``.
    Deployment/tenant-admin configured, so the directory URL may be an internal
    host - reached directly like the Redfish/Vault endpoints, not via the tenant
    SSRF guard.
    """

    class Kind(models.TextChoices):
        ACME = "acme", "ACME"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="issuers"
    )
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.ACME)
    enabled = models.BooleanField(default=True)

    directory_url = models.URLField(
        help_text="ACME directory URL, e.g. https://acme-v02.api.letsencrypt.org/"
        "directory or https://stepca.example.lan/acme/acme/directory.",
    )
    contact_email = models.CharField(max_length=255, blank=True, default="")
    # External Account Binding key id (public); the HMAC lives in ``secrets``.
    eab_kid = models.CharField(max_length=255, blank=True, default="")
    verify_tls = models.BooleanField(default=True)
    # PEM of the CA certificate(s) that sign the directory's TLS certificate -
    # a private root like step-ca's. Public, so plain text. Trusted *in
    # addition to* the server's trust store (monitoring.acme_trust).
    ca_certificate = models.TextField(blank=True, default="", db_default="")

    class DnsProvider(models.TextChoices):
        MANUAL = "", "Manual"
        RFC2136 = "rfc2136", "RFC2136 / TSIG"
        GSS_TSIG = "gss-tsig", "Windows AD DNS (GSS-TSIG)"

    # How DNS-01 challenges are published. "" = manual (the operator publishes
    # the TXT record); a provider auto-publishes it so orders self-validate.
    # Pluggable: RFC2136 (BIND, Samba AD, PowerDNS, Knot, …) and GSS-TSIG for
    # Windows AD DNS (Kerberos secure dynamic update, needs a service-account
    # keytab + the `gssapi` package).
    dns_provider = models.CharField(
        max_length=16, choices=DnsProvider.choices, blank=True, default=""
    )
    # Provider config (server, port, zone, key name/algorithm, ttl). The TSIG
    # secret is a credential and lives in ``secrets``, never here.
    dns_settings = models.JSONField(default=dict, blank=True)
    # Set once the ACME account is registered; the account key is in the secret
    # store at ``account_ref`` (never on this row).
    account_uri = models.CharField(max_length=512, blank=True, default="")
    account_ref = models.CharField(max_length=200, blank=True, default="")
    #: The store the account key was written to (#511); blank before 0.20.
    account_provider = models.CharField(max_length=32, blank=True, default="", db_default="")
    secrets = EncryptedJSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="issuers",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_issuer_name")
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"

    def clean(self):
        from django.core.exceptions import ValidationError

        from .acme_trust import CaCertificateError, normalize

        try:
            self.ca_certificate = normalize(self.ca_certificate)
        except CaCertificateError as exc:
            raise ValidationError({"ca_certificate": str(exc)}) from exc


class AcmeOrder(TimestampedModel):
    """One ACME issuance order - fulfilling a :class:`CertificateRequest`'s CSR
    against an :class:`Issuer`.

    Carries the challenge data the operator (or a DNS connector) must satisfy -
    DNS-01 TXT records or HTTP-01 tokens - and the order's lifecycle. On success
    the issued certificate is imported as a :class:`Certificate` and linked.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        READY = "ready", "Ready"
        PROCESSING = "processing", "Processing"
        VALID = "valid", "Valid"
        INVALID = "invalid", "Invalid"
        ERRORED = "errored", "Errored"

    class Challenge(models.TextChoices):
        DNS01 = "dns-01", "DNS-01"
        HTTP01 = "http-01", "HTTP-01"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="acme_orders"
    )
    issuer = models.ForeignKey(
        Issuer, on_delete=models.CASCADE, related_name="orders"
    )
    request = models.ForeignKey(
        CertificateRequest, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="acme_orders",
    )
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    challenge_type = models.CharField(
        max_length=8, choices=Challenge.choices, default=Challenge.DNS01
    )
    identifiers = models.JSONField(default=list, blank=True)
    order_url = models.CharField(max_length=512, blank=True, default="")
    # What the operator must publish to pass validation - a list of
    # {identifier, type, status, and the DNS record or HTTP token fields}.
    challenges = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True, default="")
    issued_certificate = models.ForeignKey(
        "Certificate", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="acme_orders",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="acme_orders",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status"])]

    def __str__(self) -> str:
        return f"ACME order {', '.join(self.identifiers or [])} ({self.status})"


class WatchedEndpoint(TimestampedModel):
    """A bare TLS endpoint (``host:port`` [+ SNI]) whose certificate Danbyte
    polls on a schedule, with **no device or IP modelled**. It reuses the
    ``tls_cert`` collector via :mod:`monitoring.watched_endpoints`; observed
    certificates land in the Certificates inventory like any other ``tls_cert``
    observation. Deliberately isolated from the IP-anchored check engine.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="watched_endpoints"
    )
    host = models.CharField(
        max_length=255, help_text="Hostname or IP to connect to."
    )
    port = models.PositiveIntegerField(default=443)
    server_name = models.CharField(
        max_length=255, blank=True, default="",
        help_text="SNI / server name to request; blank uses the host.",
    )
    interval_seconds = models.PositiveIntegerField(
        default=86400, help_text="How often to re-read the certificate."
    )
    enabled = models.BooleanField(default=True)
    allow_self_signed = models.BooleanField(
        default=False,
        help_text="Treat a self-signed certificate as healthy (up) instead of "
        "degraded - for endpoints that are self-signed by design. Expiry and "
        "not-yet-valid still degrade.",
    )
    last_run_at = models.DateTimeField(null=True, blank=True)
    #: The last run that got a certificate. ``last_certificate`` is from then.
    last_read_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=12, blank=True, default="")
    last_detail = models.JSONField(default=dict, blank=True)
    last_certificate = models.ForeignKey(
        "Certificate", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["host", "port"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "host", "port", "server_name"],
                name="uniq_watched_endpoint",
            )
        ]
        indexes = [models.Index(fields=["tenant", "enabled"])]

    def __str__(self) -> str:
        sni = f" ({self.server_name})" if self.server_name else ""
        return f"{self.host}:{self.port}{sni}"


class MaintenanceEventKind(models.TextChoices):
    MAINTENANCE = "maintenance", "Maintenance"
    OUTAGE = "outage", "Outage"


class MaintenanceEvent(TimestampedModel):
    """A provider maintenance window or an outage, tracked against inventory.

    The window is the heart of it: Danbyte already has the "expected downtime"
    primitive in :class:`Silence`, so a confirmed maintenance window will *own*
    a silence rather than growing a rival suppression mechanism (the ``silence``
    FK is the seam; wiring lands with the Silence device/circuit matcher).
    ``raw_email`` keeps the provider's original notification next to what was
    parsed out of it - the audit trail issue #20 asks for.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="maintenance_events"
    )
    kind = models.CharField(
        max_length=12,
        choices=MaintenanceEventKind.choices,
        default=MaintenanceEventKind.MAINTENANCE,
    )
    #: A row from the tenant's editable /statuses catalog (``available_to``
    #: contains ``maintenanceevent``). The row's ``suppresses_alerts`` and
    #: ``is_closed`` flags carry the workflow semantics, so users can rename
    #: the seeded rows or add their own without losing behaviour.
    status = models.ForeignKey(
        "api.Status", on_delete=models.PROTECT, related_name="maintenance_events"
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    provider = models.ForeignKey(
        "api.Provider",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="maintenance_events",
        help_text="The carrier this came from; empty for internal work.",
    )
    #: The provider's own reference ("MAINT-123456") - dedup key for ingestion.
    external_ref = models.CharField(max_length=120, blank=True, default="")

    starts_at = models.DateTimeField()
    #: Outages start without a known end; maintenance always has one.
    ends_at = models.DateTimeField(null=True, blank=True)
    #: Estimated time to restore - outages only.
    etr = models.DateTimeField(null=True, blank=True)

    # ── Recurrence (maintenance only). A recurring event repeats every day,
    # or on ``recurrence_weekdays``, from ``recurrence_start_time`` for
    # ``recurrence_duration`` minutes, in ``timezone``; ``starts_at`` and
    # ``ends_at`` are then the span it is valid in (no end = until changed).
    # One row, never a row per occurrence: monitoring.recurrence answers
    # "which occurrences" for everything that reads the window.
    RECURRENCE_CHOICES = [("", "None"), ("daily", "Daily"), ("weekly", "Weekly")]
    recurrence = models.CharField(
        max_length=8, choices=RECURRENCE_CHOICES, blank=True, default="", db_default="",
    )
    #: 0 = Monday ... 6 = Sunday.
    recurrence_weekdays = models.JSONField(default=list, blank=True, db_default=[])
    recurrence_start_time = models.TimeField(null=True, blank=True)
    #: Minutes.
    recurrence_duration = models.PositiveIntegerField(null=True, blank=True)
    #: IANA zone the start time is read in.
    timezone = models.CharField(max_length=64, blank=True, default="", db_default="")

    #: The suppression this event drives while its window is open.
    silence = models.OneToOneField(
        Silence,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="maintenance_event",
    )
    #: The notification this event was parsed from, verbatim.
    raw_email = models.TextField(blank=True, default="")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["-starts_at"]
        constraints = [
            # One event per provider ticket: re-ingesting a notification
            # updates rather than duplicates. NULLs stay distinct so manual
            # events (no ref) are unconstrained.
            models.UniqueConstraint(
                fields=["tenant", "provider", "external_ref"],
                name="uniq_event_per_provider_ref",
                condition=~models.Q(external_ref=""),
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "kind", "status"]),
            models.Index(fields=["tenant", "starts_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.name}"

    @property
    def is_open(self) -> bool:
        return not self.status.is_closed

    @property
    def rule(self):
        """The recurrence, or None for a one-off window."""
        from .recurrence import Recurrence

        return Recurrence.of(self)

    def window_at(self, now=None):
        """``(start, end)`` of the silence this event wants now: the window
        itself, or for a recurring event the occurrence open now or next
        (None once it has run out)."""
        from datetime import timedelta

        now = now or timezone.now()
        rule = self.rule
        if rule is not None:
            return rule.next_window(now)
        # An open-ended outage still needs a bounded silence row (ends_at is
        # NOT NULL by design); ETR when known, else a rolling day that each
        # resync pushes forward while the outage stays open.
        return self.starts_at, self.ends_at or self.etr or (now + timedelta(days=1))

    def occurrences(self, start, end) -> list:
        """The event's windows overlapping ``[start, end)``: its occurrences,
        or the one window. An open-ended outage runs to ``end``."""
        rule = self.rule
        if rule is not None:
            return rule.between(start, end)
        if self.starts_at >= end or (self.ends_at is not None and self.ends_at <= start):
            return []
        return [(self.starts_at, self.ends_at or end)]

    def sync_silence(self, now=None) -> None:
        """Create, update or retire the Silence this event drives.

        The silence mirrors the event's window and matches the devices its
        impacts name - alerts for them are still tracked during the window,
        just not delivered. No device impacts → no silence (a blanket mute is
        never implied), and a terminal status retires it.
        """
        device_ids = list(
            self.impacts.filter(object_type="api.device").values_list(
                "object_id", flat=True
            )
        )
        # Suppression is a property of the status row: a tentative window is
        # a rumour, suppression starts when the row says so ("Confirmed",
        # "Investigating", or whatever the operator renamed those to).
        wants = (
            self.status.suppresses_alerts
            and bool(device_ids)
            and self.starts_at is not None
        )
        window = self.window_at(now) if wants else None
        if window is None:
            if self.silence_id:
                silence, self.silence = self.silence, None
                type(self).objects.filter(pk=self.pk).update(silence=None)
                silence.delete()
            _window_changed(self)
            return

        # A recurring event's silence is its current or next occurrence, moved
        # on by the alert-maintenance tick once that one ends.
        starts, ends = window
        label = f"{self.get_kind_display()}: {self.name}"
        if self.silence_id:
            Silence.objects.filter(pk=self.silence_id).update(
                reason=label[:255], starts_at=starts, ends_at=ends
            )
            silence = self.silence
            silence.starts_at, silence.ends_at = starts, ends
        else:
            silence = Silence.objects.create(
                tenant=self.tenant,
                reason=label[:255],
                starts_at=starts,
                ends_at=ends,
                created_by=self.created_by,
            )
            self.silence = silence
            type(self).objects.filter(pk=self.pk).update(silence=silence)
        silence.match_devices.set(device_ids)
        _window_changed(self)


def _window_changed(event) -> None:
    """Tell whoever mirrors the window - sent only after the silence and its
    devices are settled, so a listener reads the final shape, never a half."""
    from .signals import maintenance_window_changed

    maintenance_window_changed.send(sender=type(event), event=event)


class EventImpactLevel(models.TextChoices):
    NO_IMPACT = "no_impact", "No impact"
    REDUCED_REDUNDANCY = "reduced_redundancy", "Reduced redundancy"
    DEGRADED = "degraded", "Degraded"
    OUTAGE = "outage", "Outage"


class EventImpact(TimestampedModel):
    """What an event touches - the Document/TaskLink generic-reference pattern
    (label + id + denormalised site) plus how hard it hits."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="event_impacts"
    )
    event = models.ForeignKey(
        MaintenanceEvent, on_delete=models.CASCADE, related_name="impacts"
    )
    object_type = models.CharField(
        max_length=64, help_text="Model label, e.g. api.circuit."
    )
    object_id = models.UUIDField()
    object_site_id = models.UUIDField(null=True, blank=True, db_index=True)
    level = models.CharField(
        max_length=20,
        choices=EventImpactLevel.choices,
        default=EventImpactLevel.OUTAGE,
    )
    note = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "object_type", "object_id"],
                name="uniq_impact_per_event_object",
            ),
        ]
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def __str__(self) -> str:
        return f"{self.event_id} → {self.object_type}:{self.object_id} ({self.level})"


# ─── Service level agreements ───────────────────────────────────────────────
#
# An agreement says what availability is promised, over what period, in which
# hours, and how each status counts. Check groups say what is measured on a
# class of equipment; members say which objects are in it. Figures are
# computed from status changes by monitoring/sla.py and kept per period in
# SlaPeriodResult, frozen once the grace window after the period has passed -
# so March reads the same in December. docs/features/sla.md.


class HolidayCalendar(TimestampedModel):
    """Dates no agreement that uses it measures - one per tenant or a few
    (per country, per customer). Shared so a bank holiday is entered once."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="holiday_calendars"
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="")
    #: [{"date": "2026-12-25", "name": "Christmas Day", "yearly": true}, ...]; early
    #: rows hold plain ISO strings (sla_time.holiday reads both).
    dates = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_holiday_calendar_name"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SlaPeriod(models.TextChoices):
    MONTH = "month", "Calendar month"
    QUARTER = "quarter", "Calendar quarter"
    YEAR = "year", "Calendar year"
    ROLLING_7 = "rolling_7", "Last 7 days"
    ROLLING_30 = "rolling_30", "Last 30 days"
    ROLLING_90 = "rolling_90", "Last 90 days"


def default_burn_alerts() -> list[dict]:
    """The SRE workbook's page and ticket rules for a 30-day budget: 2 % of it
    in an hour, and 5 % in six hours."""
    return [
        {"name": "fast", "long_min": 60, "short_min": 5, "burn": 14.4, "on": True},
        {"name": "slow", "long_min": 360, "short_min": 30, "burn": 6.0, "on": True},
    ]


class SlaAgreement(TimestampedModel):
    """The contract: a target over a period, and how the time is counted."""

    STATUS_CHOICES = [("draft", "Draft"), ("active", "Active"), ("archived", "Archived")]
    AGGREGATION_CHOICES = [
        ("mean", "Average of members"), ("worst", "Worst member"),
        # A service built from parts in series: down while any unit is down.
        ("all", "All must be up"),
    ]
    #: The fields a revision snapshots: change one mid-period and the closed
    #: periods keep the rules they ran under.
    RULE_FIELDS = (
        "target_pct", "warning_pct", "period", "timezone", "service_hours",
        "holiday_calendar_id", "count_degraded_as", "count_stale_as",
        "count_unknown_as", "exclude_maintenance", "min_outage_seconds",
        "aggregation", "effective_from",
        # Money is part of the contract: a frozen period keeps the credit it
        # was worked out under.
        "credit_tiers", "period_fee", "currency",
        "objectives", "objectives_in_state",
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="sla_agreements")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, default="")
    #: Who the agreement is for: the tenant itself (the default - often the
    #: customer *is* the tenant), some of its sites, a contact, or a name.
    provided_for = models.CharField(
        max_length=8, default="tenant",
        choices=[("tenant", "This tenant"), ("sites", "Sites"),
                 ("contact", "A contact"), ("name", "A name")],
    )
    sites = models.ManyToManyField("api.Site", blank=True, related_name="sla_agreements")
    customer = models.ForeignKey(
        "api.Contact", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sla_agreements",
    )
    #: Free text when ``provided_for`` is "name".
    customer_name = models.CharField(max_length=150, blank=True, default="")
    target_pct = models.DecimalField(max_digits=6, decimal_places=3)
    #: "At risk" below this; null means at risk once 75 % of the budget is spent.
    warning_pct = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    period = models.CharField(max_length=12, choices=SlaPeriod.choices, default=SlaPeriod.MONTH)
    #: Period boundaries and service hours are read in this zone; blank = the
    #: tenant's display timezone.
    timezone = models.CharField(max_length=64, blank=True, default="")
    #: {"mon": [["08:00", "17:00"]], ...}; empty = around the clock.
    service_hours = models.JSONField(default=dict, blank=True)
    holiday_calendar = models.ForeignKey(
        HolidayCalendar, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="agreements",
    )
    count_degraded_as = models.CharField(
        max_length=10, default="up", choices=[("up", "Up"), ("down", "Down")]
    )
    count_stale_as = models.CharField(
        max_length=10, default="down",
        choices=[("unmeasured", "Not measured"), ("down", "Down")],
    )
    #: Set by the upgrade to 0.22: from then on stale counts as down here
    #: (:mod:`monitoring.sla_stale`). Null: nothing waits.
    stale_down_from = models.DateTimeField(null=True, blank=True)
    #: ``{"at", "before", "after"}`` of a rolling agreement that changed.
    stale_switched = models.JSONField(default=dict, blank=True, db_default={})
    count_unknown_as = models.CharField(
        max_length=10, default="unmeasured",
        choices=[("unmeasured", "Not measured"), ("down", "Down")],
    )
    exclude_maintenance = models.BooleanField(default=True)
    #: Outages shorter than this count as up.
    min_outage_seconds = models.PositiveIntegerField(default=0)
    aggregation = models.CharField(max_length=10, choices=AGGREGATION_CHOICES, default="mean")
    #: {"icmp": 5, "ssh": 300} - p95 targets per check kind, reported beside
    #: availability, never folded into it.
    latency_objectives = models.JSONField(default=dict, blank=True)
    #: ``[{"kind": "icmp", "threshold_ms": 20, "target_pct": 99}, ...]`` -
    #: each its own figure and budget, counted in probes (sla_objectives).
    objectives = models.JSONField(default=list, blank=True)
    #: The agreement's state is the worst of availability and the objectives;
    #: off, objectives are reported and alerted on but never change it.
    objectives_in_state = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active")
    #: Nothing before this date is computed.
    effective_from = models.DateField(null=True, blank=True)
    #: The revision now in force; bumped when a RULE_FIELDS value changes.
    revision = models.PositiveIntegerField(default=1)
    #: The tier it was made from; syncing copies the template's rules in as a
    #: new revision (monitoring.sla_template).
    template = models.ForeignKey(
        "monitoring.SlaTemplate", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="agreements",
    )

    # ── Alerts and reports ──
    #: Where the agreement's alerts go: at risk, breached, coverage low, a
    #: latency objective missed - each at most once per period.
    notify_channels = models.ManyToManyField(
        "monitoring.NotificationChannel", blank=True, related_name="sla_agreements"
    )
    #: At risk once budget burns faster than this (1.0 = on pace to spend it
    #: exactly); null = only the warning line / budget share decides.
    alert_burn_rate = models.FloatField(null=True, blank=True)
    #: Burn-rate alerts over a long and a short window together (SRE
    #: multi-window): fires while both burn at or above ``burn``, resolves as
    #: soon as either drops below. See monitoring.sla_burn.
    burn_alerts = models.JSONField(default=default_burn_alerts, blank=True)
    #: What sla_burn last saw per rule - burn per window, firing, notified.
    #: Written with .update() every minute, so never audited or revisioned.
    burn_state = models.JSONField(default=dict, blank=True, editable=False)
    #: Alert when less than this share of the time was measured.
    alert_coverage_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    # ── Service credits ──
    #: ``[{"below": 99.9, "credit_pct": 10}, ...]`` - a period below a tier's
    #: availability earns its credit; the lowest tier met wins.
    credit_tiers = models.JSONField(default=list, blank=True)
    #: What one period of the service costs, for the credit as an amount.
    period_fee = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True, default="")
    #: Emailed the period's report when it freezes.
    report_recipients = models.JSONField(default=list, blank=True)
    report_format = models.CharField(
        max_length=4, default="pdf",
        choices=[("pdf", "PDF"), ("csv", "CSV"), ("both", "PDF and CSV")],
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_sla_agreement_name"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def for_label(self) -> str:
        """Who the agreement is for, as one line."""
        if self.provided_for == "sites":
            return ", ".join(self.sites.order_by("name").values_list("name", flat=True))
        if self.provided_for == "contact" and self.customer_id:
            from auth_api.people_scope import ANOTHER, current

            return ANOTHER if current().hides(self.customer) else self.customer.name
        if self.provided_for == "name" and self.customer_name:
            return self.customer_name
        return self.tenant.name

    def rules(self) -> dict:
        out = {}
        for f in self.RULE_FIELDS:
            v = getattr(self, f)
            out[f] = (str(v) if v is not None and not isinstance(v, (bool, int, dict, list, str))
                      else v)
        return out


class SlaAgreementRevision(models.Model):
    """The rules an agreement ran under from a moment on."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    agreement = models.ForeignKey(
        SlaAgreement, on_delete=models.CASCADE, related_name="revisions"
    )
    number = models.PositiveIntegerField()
    rules = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["agreement", "-number"]
        constraints = [
            models.UniqueConstraint(
                fields=["agreement", "number"], name="uniq_sla_revision_number"
            ),
        ]


class SlaCheckGroup(TimestampedModel):
    """What is measured on one class of equipment in an agreement: which
    checks count, and (optionally) which devices join by selector."""

    TARGET_CHOICES = [("primary", "Primary address"), ("all", "Every address")]
    COMBINE_CHOICES = [("all", "All must pass"), ("weighted", "Weighted")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    agreement = models.ForeignKey(
        SlaAgreement, on_delete=models.CASCADE, related_name="check_groups"
    )
    name = models.CharField(max_length=150)
    position = models.PositiveIntegerField(default=0)
    #: Which of a device's addresses its checks are read from.
    target = models.CharField(max_length=10, choices=TARGET_CHOICES, default="primary")
    combine = models.CharField(max_length=10, choices=COMBINE_CHOICES, default="all")
    weight = models.FloatField(default=1.0)
    #: Devices matching the selector join the agreement without being added.
    #: Off: only explicit members.
    use_selector = models.BooleanField(default=False)
    match_sites = models.ManyToManyField("api.Site", blank=True, related_name="+")
    match_roles = models.ManyToManyField("api.DeviceRole", blank=True, related_name="+")
    match_device_types = models.ManyToManyField("api.DeviceType", blank=True, related_name="+")
    match_platforms = models.ManyToManyField("api.Platform", blank=True, related_name="+")
    #: Tag slugs; a device must carry all of them.
    match_tags = models.JSONField(default=list, blank=True)
    #: Glob on the device name, case-insensitive.
    match_name = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ["agreement", "position", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["agreement", "name"], name="uniq_sla_group_name"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SlaCheckItem(models.Model):
    """One check template in a group. Informational items are computed and
    shown beside the counted ones, never in the figure."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    group = models.ForeignKey(SlaCheckGroup, on_delete=models.CASCADE, related_name="items")
    template = models.ForeignKey(CheckTemplate, on_delete=models.CASCADE, related_name="+")
    counts = models.BooleanField(default=True)
    weight = models.FloatField(default=1.0)
    #: Under weighted combining, a required item down still downs the object.
    required = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["group", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["group", "template"], name="uniq_sla_item_template"
            ),
        ]


class SlaMember(TimestampedModel):
    """An object in an agreement. Removing one sets ``left_at`` so a closed
    period still counts it; ``excluded`` keeps a selector match out."""

    #: A virtual chassis stands for a switch stack as one member (not a
    #: choices list: adding a type needs no migration).
    OBJECT_TYPES = ("api.device", "api.virtualmachine", "api.ipaddress", "api.prefix",
                    "api.circuit", "api.virtualchassis")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    agreement = models.ForeignKey(SlaAgreement, on_delete=models.CASCADE, related_name="members")
    group = models.ForeignKey(SlaCheckGroup, on_delete=models.CASCADE, related_name="members")
    object_type = models.CharField(max_length=40)
    object_id = models.UUIDField()
    #: Denormalised for site-scoped reads and writes.
    object_site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    #: Members sharing a label count as down only when all of them are down.
    redundancy_group = models.CharField(max_length=100, blank=True, default="")
    #: A circuit's checks are read from this address when set - typically the
    #: provider's far-end gateway - instead of the addresses cabled to its ends.
    monitor_ip = models.ForeignKey(
        "api.IPAddress", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    excluded = models.BooleanField(default=False)
    joined_at = models.DateTimeField(default=timezone.now)
    left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["agreement", "group", "object_type"]
        constraints = [
            models.UniqueConstraint(
                fields=["agreement", "group", "object_type", "object_id"],
                name="uniq_sla_member",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "object_type", "object_id"])]


class SlaExclusion(TimestampedModel):
    """Time an agreement (or one member) does not count - a noted reason,
    written by someone, audit-logged. Allowed until the period freezes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    agreement = models.ForeignKey(SlaAgreement, on_delete=models.CASCADE, related_name="exclusions")
    member = models.ForeignKey(
        SlaMember, on_delete=models.CASCADE, null=True, blank=True, related_name="exclusions"
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    reason = models.TextField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["-starts_at"]


class SlaPeriodResult(models.Model):
    """An agreement's figure for one period.

    ``open`` while the period runs, ``closed`` once it ends (still recomputed
    while exclusions can be added), ``frozen`` after the grace window - never
    touched again. A rolling agreement keeps one ``rolling`` row."""

    STATES = [("open", "Open"), ("closed", "Closed"), ("frozen", "Frozen"), ("rolling", "Rolling")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    agreement = models.ForeignKey(SlaAgreement, on_delete=models.CASCADE, related_name="results")
    #: "2026-09", "2026-Q3", "2026", or "rolling".
    period_key = models.CharField(max_length=16)
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    state = models.CharField(max_length=8, choices=STATES, default="open")
    revision = models.PositiveIntegerField(default=1)
    #: The headline: availability, coverage, budget, state vs target.
    figures = models.JSONField(default=dict)
    #: Per unit (a member, or a redundancy group) and per member, with the
    #: seconds needed to recompute a partial figure for a scoped viewer.
    units = models.JSONField(default=list)
    incidents = models.JSONField(default=list)
    days = models.JSONField(default=list)
    computed_at = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(null=True, blank=True)
    frozen_at = models.DateTimeField(null=True, blank=True)
    #: {event key: when it was sent} - so each alert goes once per period.
    alerts_sent = models.JSONField(default=dict, blank=True)
    report_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["agreement", "-period_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["agreement", "period_key"], name="uniq_sla_period_result"
            ),
        ]


# ─── SLA incident follow-up (0.18) ─────────────────────────────────────────
# An incident is a run of down time in a stored period (SlaPeriodResult.
# incidents); follow-up is what people add to it afterwards. None of it
# changes a figure: a disputed incident still counts until an exclusion says
# otherwise. docs/features/sla.md#incident-follow-up.


class SlaIncidentCause(TimestampedModel):
    """One entry of a tenant's cause catalog. Starts empty; the docs suggest
    entries, nothing is seeded."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="sla_causes")
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="")
    color = models.CharField(max_length=7, blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_sla_cause_name"),
        ]

    def __str__(self) -> str:
        return self.name


class SlaIncidentFollowUp(TimestampedModel):
    """Cause, ticket, note and dispute for one incident, keyed by the unit it
    happened to and when it started."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    agreement = models.ForeignKey(
        SlaAgreement, on_delete=models.CASCADE, related_name="incident_follow_ups"
    )
    #: The incident's unit key and start, as stored in the period's incidents.
    unit = models.CharField(max_length=200)
    started_at = models.DateTimeField()
    cause = models.ForeignKey(
        SlaIncidentCause, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="follow_ups",
    )
    ticket_url = models.URLField(max_length=500, blank=True, default="")
    note = models.TextField(blank=True, default="")
    disputed = models.BooleanField(default=False)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["agreement", "-started_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["agreement", "unit", "started_at"], name="uniq_sla_incident_follow_up"
            ),
        ]


# ─── SLA scheduled reports (0.18) ──────────────────────────────────────────


class SlaReportSchedule(TimestampedModel):
    """A report emailed weekly or monthly: one agreement's, or - with no
    agreement - the overview of every agreement. Sent by the SLA timer
    (monitoring.sla_schedule); a failed send is tried again on the next run."""

    FREQUENCIES = [("weekly", "Weekly"), ("monthly", "Monthly")]
    PERIODS = [("current", "This period"), ("previous", "Last period")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    #: Null: the overview report across the tenant's agreements.
    agreement = models.ForeignKey(
        SlaAgreement, on_delete=models.CASCADE, null=True, blank=True,
        related_name="report_schedules",
    )
    frequency = models.CharField(max_length=8, choices=FREQUENCIES, default="monthly")
    #: Weekly: 0 = Monday. Monthly: the day of the month, 1-28.
    weekday = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(6)])
    day_of_month = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(28)])
    #: Local hour (the agreement's timezone; the tenant's for the overview).
    hour = models.PositiveSmallIntegerField(default=7, validators=[MaxValueValidator(23)])
    #: Which period the report is for.
    period = models.CharField(max_length=8, choices=PERIODS, default="previous")
    recipients = models.JSONField(default=list, blank=True)
    report_format = models.CharField(
        max_length=4, default="pdf",
        choices=[("pdf", "PDF"), ("csv", "CSV"), ("both", "PDF and CSV")],
    )
    enabled = models.BooleanField(default=True)
    #: The last successful send; the next one is due at the first slot after it.
    report_sent_at = models.DateTimeField(null=True, blank=True)
    #: The last failure, cleared by a successful send.
    last_error = models.TextField(blank=True, default="", editable=False)
    last_attempt_at = models.DateTimeField(null=True, blank=True, editable=False)
    failures = models.PositiveIntegerField(default=0, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["agreement", "frequency", "created_at"]


# ─── SLA templates (0.18) ──────────────────────────────────────────────────


class SlaTemplate(TimestampedModel):
    """A tier such as Gold, Silver or Bronze: the target, hours, counting
    rules, objectives and credit tiers an agreement can be created from and
    re-synced with. Syncing writes a new revision on the agreement, so closed
    and frozen periods keep the rules they ran under. None are seeded."""

    #: Agreement fields a template holds - the rules, less "counts from".
    FIELDS = (
        "target_pct", "warning_pct", "period", "timezone", "service_hours",
        "holiday_calendar_id", "count_degraded_as", "count_stale_as",
        "count_unknown_as", "exclude_maintenance", "min_outage_seconds",
        "aggregation", "objectives", "objectives_in_state",
        "credit_tiers", "period_fee", "currency",
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="sla_templates")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, default="")
    target_pct = models.DecimalField(max_digits=6, decimal_places=3)
    warning_pct = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    period = models.CharField(max_length=12, choices=SlaPeriod.choices, default=SlaPeriod.MONTH)
    timezone = models.CharField(max_length=64, blank=True, default="")
    service_hours = models.JSONField(default=dict, blank=True)
    holiday_calendar = models.ForeignKey(
        HolidayCalendar, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sla_templates",
    )
    count_degraded_as = models.CharField(
        max_length=10, default="up", choices=[("up", "Up"), ("down", "Down")]
    )
    count_stale_as = models.CharField(
        max_length=10, default="down",
        choices=[("unmeasured", "Not measured"), ("down", "Down")],
    )
    count_unknown_as = models.CharField(
        max_length=10, default="unmeasured",
        choices=[("unmeasured", "Not measured"), ("down", "Down")],
    )
    exclude_maintenance = models.BooleanField(default=True)
    min_outage_seconds = models.PositiveIntegerField(default=0)
    aggregation = models.CharField(
        max_length=10, choices=SlaAgreement.AGGREGATION_CHOICES, default="mean")
    objectives = models.JSONField(default=list, blank=True)
    objectives_in_state = models.BooleanField(default=False)
    credit_tiers = models.JSONField(default=list, blank=True)
    period_fee = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_sla_template_name"),
        ]

    def __str__(self) -> str:
        return self.name

    def values(self) -> dict:
        """``{agreement field: value}`` as the template sets them."""
        return {f: getattr(self, f) for f in self.FIELDS}
