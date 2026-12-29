"""Outbound webhooks - POST a payload to an external URL when objects change.

Tenant-scoped: each tenant configures its own webhooks. Delivery is fired from
post_save / post_delete signals (see ``webhooks.py``) and runs off the request
path on the RQ ``low`` queue, so a delivery failure can never break a save.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models

from api.models import NumIdMixin
from api.vrf_placement import PINNED, VRF_MODE_CHOICES
from core.models import SettingsRow, TimestampedModel
from monitoring.secrets import EncryptedJSONField


class Webhook(TimestampedModel):
    HTTP_METHOD_CHOICES = [
        ("POST", "POST"),
        ("PUT", "PUT"),
        ("PATCH", "PATCH"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="webhooks"
    )
    name = models.CharField(max_length=128)
    enabled = models.BooleanField(default=True)
    object_types = models.JSONField(
        default=list,
        help_text="Object-type slugs this fires for (see the RBAC registry), "
                  "or [\"*\"] for every type.",
    )
    on_create = models.BooleanField(default=True)
    on_update = models.BooleanField(default=True)
    on_delete = models.BooleanField(default=False)
    # One message when an import is through, beside those per object.
    on_import = models.BooleanField(default=False, db_default=False)

    payload_url = models.URLField(max_length=512)
    http_method = models.CharField(
        max_length=8, choices=HTTP_METHOD_CHOICES, default="POST"
    )
    http_content_type = models.CharField(
        max_length=100, default="application/json"
    )
    # Encrypted at rest (same Fernet backend as SMTP/SNMP secrets). Reads
    # round-trip the plain string; empty decrypts to a falsy value.
    secret = EncryptedJSONField(
        blank=True, default="",
        help_text="When set, payloads are signed: the hex HMAC-SHA512 of the "
                  "body is sent in the X-Danbyte-Signature header.",
    )
    additional_headers = models.TextField(
        blank=True, default="",
        help_text="Extra request headers, one 'Name: value' per line.",
    )
    ssl_verification = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_webhook_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name

    def matches(self, slug: str, event: str) -> bool:
        """Does this webhook fire for ``slug`` on ``event`` (created/updated/
        deleted/import_finished)?"""
        if not self.enabled:
            return False
        from auth_api.object_types import announced

        if not announced(self.object_types, slug):
            return False
        return {
            "created": self.on_create,
            "updated": self.on_update,
            "deleted": self.on_delete,
            "import_finished": self.on_import,
        }.get(event, False)


class AutomationTarget(TimestampedModel):
    """A runner Danbyte can dispatch a deploy to - an Ansible AWX/AAP job
    template, a generic signed webhook (Jenkins/GitLab/Rundeck), or a Danbyte
    script. Danbyte fires the trigger; the runner holds device creds and does
    the push."""

    import uuid as _uuid

    KIND_CHOICES = [
        ("awx", "Ansible AWX / AAP"),
        ("webhook", "Generic webhook"),
        ("script", "Danbyte script"),
    ]

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="automation_targets"
    )
    name = models.CharField(max_length=128)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default="awx")
    enabled = models.BooleanField(default=True)
    base_url = models.URLField(
        max_length=512, blank=True, default="",
        help_text="AWX/AAP controller URL (e.g. https://awx.example.com) or, for "
                  "a generic webhook, the full POST URL. Unused for a script.",
    )
    #: The script a ``script`` target runs (same tenant). It must declare a
    #: ``device_ids`` parameter; see integrations.script_targets.
    script = models.ForeignKey(
        "scripting.Script", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="automation_targets",
    )
    job_template_id = models.CharField(
        max_length=64, blank=True, default="",
        help_text="AWX job-template id to launch (AWX kind only).",
    )
    # Encrypted at rest - an AWX bearer token is lateral movement into the
    # automation platform if the DB leaks.
    token = EncryptedJSONField(
        blank=True, default="",
        help_text="AWX bearer token / webhook signing secret. Write-only.",
    )
    #: Results signed over the body alone are taken too (script_targets.verify).
    #: The upgrade turned it on for the runners there were; a new target can't.
    accept_old_signature = models.BooleanField(
        default=False, db_default=False,
        help_text="Accept results signed without the run id, from a webhook runner "
                  "that isn't changed yet. Can't be set on a new target.",
    )
    #: When a result last came with the old signature.
    old_signature_at = models.DateTimeField(null=True, blank=True, editable=False)
    ssl_verify = models.BooleanField(default=True)
    extra_vars = models.JSONField(
        default=dict, blank=True,
        help_text="Extra vars merged into the AWX launch / webhook payload.",
    )
    # Optional opt-in: auto-dispatch when a matching object changes (P2.5).
    auto_on_change = models.BooleanField(default=False)
    #: The scheduled drift check (integrations.dispatch_drift) starts this target
    #: for every device. Only for a job that reads and reports: one that writes
    #: configuration would write it to all of them at each run.
    drift_check = models.BooleanField(
        default=False, db_default=False,
        help_text="Use for scheduled drift checks. Only for jobs that check and "
                  "never change a device.",
    )
    object_types = models.JSONField(
        default=list,
        help_text="Object-type slugs this target can deploy (default: device).",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_automationtarget_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class DeployRun(TimestampedModel):
    """A record of one dispatch to an AutomationTarget (P2.6)."""

    import uuid as _uuid

    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("launched", "Launched"),
        ("running", "Running"),
        ("unknown", "Unknown"),
        ("succeeded", "Succeeded"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
    ]
    #: A run in one of these has its outcome and is never changed again.
    #: ``unknown`` isn't one: AWX or a person can still say how it ended.
    FINAL_STATUSES = ("succeeded", "failed", "cancelled")

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="deploy_runs"
    )
    target = models.ForeignKey(
        AutomationTarget, on_delete=models.SET_NULL, null=True,
        related_name="runs",
    )
    target_name = models.CharField(max_length=128)
    event = models.CharField(max_length=32, default="manual")
    #: The ids dispatched. Named for devices because that is the stored
    #: column and the payload key runners read; ``object_type`` says what
    #: they are (``virtualmachine`` for a provision run).
    device_ids = models.JSONField(default=list)
    object_type = models.CharField(
        max_length=64, default="device", db_default="device",
    )
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default="queued"
    )
    detail = models.TextField(blank=True, default="")
    # When the dispatch reached launched/failed, and again when a script run
    # or a runner callback gave the final outcome. ``created_at`` is the
    # enqueue time, so ``finished_at - created_at`` is the latency.
    finished_at = models.DateTimeField(null=True, blank=True)
    #: The script run a ``script`` target started. Its end sets the final
    #: status (succeeded/failed) of this run.
    script_run = models.ForeignKey(
        "scripting.ScriptRun", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="deploy_runs",
    )
    # Retry bookkeeping: ``attempt`` is 1 for the first run, +1 per retry;
    # ``retry_of`` points at the original run so a chain stays linkable.
    attempt = models.PositiveSmallIntegerField(default=1)
    retry_of = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="retries",
    )

    #: The pipeline run this dispatch is one step of, and which step
    #: (1-based). Null for a plain single-target deploy.
    pipeline_run = models.ForeignKey(
        "DeployPipelineRun", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="step_runs",
    )
    pipeline_step = models.PositiveSmallIntegerField(null=True, blank=True)
    #: The runner was asked to only report what it would do.
    dry_run = models.BooleanField(default=False, db_default=False)
    #: A step that waits for its result, until ``result_deadline``. A webhook
    #: run then fails. An AWX run keeps its state, and the pipeline fails.
    wait_for_result = models.BooleanField(default=False, db_default=False)
    result_deadline = models.DateTimeField(null=True, blank=True)
    #: Lines a runner reported through the result callback. Append-only,
    #: capped (see ``script_targets.LOG_LIMIT``).
    log = models.TextField(blank=True, default="", db_default="")
    #: AWX only (integrations.awx). When it was asked to start the job: set
    #: once, just before the request, so a run is never sent twice.
    sent_at = models.DateTimeField(null=True, blank=True)
    #: The address it was sent to, without a login in it. A job number means
    #: nothing in another AWX.
    sent_to = models.CharField(max_length=512, blank=True, default="", db_default="")
    job_id = models.CharField(max_length=32, blank=True, default="", db_default="")
    #: ``job``, or ``workflow_job`` for a template that AWX splits in slices.
    job_type = models.CharField(max_length=16, blank=True, default="", db_default="")
    #: When AWX was last asked how the job is, what came of it, and when to
    #: ask again (null: no more).
    asked_at = models.DateTimeField(null=True, blank=True)
    last_answer = models.CharField(max_length=300, blank=True, default="", db_default="")
    next_ask_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["pipeline_run", "pipeline_step"],
                condition=models.Q(pipeline_run__isnull=False),
                name="uniq_deployrun_pipeline_step",
            )
        ]
        indexes = [
            models.Index(
                fields=["next_ask_at"],
                condition=models.Q(next_ask_at__isnull=False),
                name="deployrun_next_ask",
            )
        ]

    def __str__(self) -> str:
        return f"{self.target_name} · {self.status}"


class DeployPipeline(TimestampedModel):
    """An ordered list of automation targets run one after the other for
    the same objects. Each step starts when the one before has a final
    status; see ``integrations.pipelines``."""

    import uuid as _uuid

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="deploy_pipelines"
    )
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, default="")
    object_types = models.JSONField(
        default=list, blank=True,
        help_text="Object-type slugs this pipeline deploys (default: device).",
    )
    auto_on_change = models.BooleanField(default=False)
    enabled = models.BooleanField(default=True)
    #: Device roles this pipeline is the default for: the Deploy dialog
    #: preselects it for a device or VM with one of them.
    roles = models.ManyToManyField(
        "api.DeviceRole", blank=True, related_name="deploy_pipelines",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_deploypipeline_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class DeployPipelineStep(TimestampedModel):
    """One step of a pipeline: an automation target (same tenant)."""

    import uuid as _uuid

    DEFAULT_TIMEOUT_MINUTES = 30

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    pipeline = models.ForeignKey(
        DeployPipeline, on_delete=models.CASCADE, related_name="steps"
    )
    order = models.PositiveSmallIntegerField(default=1)
    target = models.ForeignKey(
        AutomationTarget, on_delete=models.PROTECT, related_name="pipeline_steps"
    )
    stop_on_failure = models.BooleanField(default=True)
    #: Wait for the result (webhook and AWX targets) instead of counting the
    #: step done once launched.
    wait_for_result = models.BooleanField(default=False)
    timeout_minutes = models.PositiveIntegerField(default=DEFAULT_TIMEOUT_MINUTES)

    class Meta:
        ordering = ["pipeline", "order"]

    def __str__(self) -> str:
        return f"{self.order} · {self.target}"

    @property
    def tenant_id(self):
        """The pipeline's tenant: the audit trail stamps ``tenant_id`` on
        each entry, so a step's history stays in its own tenant."""
        return self.pipeline.tenant_id if self.pipeline_id else None


class DeployPipelineRun(NumIdMixin, TimestampedModel):
    """One run of a pipeline for a set of objects. Each started step is a
    :class:`DeployRun` with ``pipeline_run`` and ``pipeline_step`` set."""

    import uuid as _uuid

    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("running", "Running"),
        ("succeeded", "Succeeded"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
    ]
    FINAL_STATUSES = ("succeeded", "failed", "cancelled")
    TRIGGER_CHOICES = [
        ("deploy", "Deploy"),
        ("on_change", "On change"),
        ("rerun", "Re-run"),
    ]

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="deploy_pipeline_runs"
    )
    pipeline = models.ForeignKey(
        DeployPipeline, on_delete=models.SET_NULL, null=True, related_name="runs"
    )
    pipeline_name = models.CharField(max_length=128)
    object_type = models.CharField(max_length=64, default="device")
    object_ids = models.JSONField(default=list)
    trigger = models.CharField(max_length=16, choices=TRIGGER_CHOICES, default="deploy")
    rerun_of = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="reruns"
    )
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    dry_run = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="queued")
    detail = models.TextField(blank=True, default="")
    #: The steps as they were when the run started, so editing the pipeline
    #: never changes a run in flight: ``[{target, target_name, kind,
    #: stop_on_failure, wait_for_result, timeout_minutes}]``.
    steps = models.JSONField(default=list)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.pipeline_name} · {self.status}"

    @property
    def event(self) -> str:
        """The deploy event each step is dispatched with."""
        return "auto" if self.trigger == "on_change" else "manual"


class ConfigPush(TimestampedModel):
    """What a push tool last put on a device, one row per file path.

    The counterpart of :class:`DeviceConfigState`, which compares intended
    against what is *running*: this compares the current render against what
    was last *pushed*, so a device page can say "the model changed since the
    last push" before anyone touches the box. The tool records the file it
    pushed (its hash, and the text for a diff); Danbyte never pushes.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="config_pushes"
    )
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="config_pushes"
    )
    #: The file, as a bundle keys it (``/etc/frr/frr.conf``). A single
    #: template's push uses that template's bundle path.
    path = models.CharField(max_length=255)
    template = models.ForeignKey(
        "api.ExportTemplate", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    bundle = models.CharField(max_length=128, blank=True, default="")
    sha256 = models.CharField(max_length=64)
    #: The pushed text, so a later render can be diffed against it. Bounded
    #: by the API; blank when the tool sent only the hash.
    output = models.TextField(blank=True, default="")
    pushed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    source = models.CharField(max_length=64, blank=True, default="")
    note = models.CharField(max_length=255, blank=True, default="")
    pushed_at = models.DateTimeField()

    class Meta:
        ordering = ["-pushed_at"]
        indexes = [models.Index(fields=["device", "path", "-pushed_at"])]

    def __str__(self) -> str:
        return f"{self.device_id} {self.path} @ {self.pushed_at:%Y-%m-%d %H:%M}"


class DeviceConfigState(TimestampedModel):
    """Latest intended-vs-actual config drift for a device (P3, drift ingest).

    A runner renders intended config from Danbyte, reads the actual running
    config off the box, and POSTs the actual (and optionally the intended) back.
    Danbyte diffs them and stores the result so the device's drift is visible in
    the UI - the read-half of the IaC loop (Golden-Config / Assurance style).
    One row per device (latest wins); history can come later.
    """

    import uuid as _uuid

    STATUS_CHOICES = [
        ("in_sync", "In sync"),
        ("drift", "Drift"),
        ("unknown", "Unknown"),
        ("error", "Error"),
    ]

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="config_states"
    )
    device = models.OneToOneField(
        "api.Device", on_delete=models.CASCADE, related_name="config_state"
    )
    template = models.ForeignKey(
        "api.ExportTemplate", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default="unknown"
    )
    intended_config = models.TextField(blank=True, default="")
    actual_config = models.TextField(blank=True, default="")
    diff = models.TextField(blank=True, default="")
    source = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Who reported the actual config (e.g. 'ansible', 'nornir').",
    )
    reported_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-reported_at"]

    def __str__(self) -> str:
        return f"{self.device_id} · {self.status}"


class DeviceConfigSnapshot(TimestampedModel):
    """An append-only history of config-drift *transitions* for a device (P3.2).

    A row is written only when the device's drift status or diff actually
    changes (see the signal in ``drift_history.py``) - so the table is an event
    log ("drifted at T1, back in sync at T2"), not one row per heartbeat. Keeps
    the diff for context; the full intended/actual blobs stay on the latest
    ``DeviceConfigState`` only.
    """

    import uuid as _uuid

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="config_snapshots"
    )
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="config_snapshots"
    )
    status = models.CharField(max_length=16)
    diff = models.TextField(blank=True, default="")
    source = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["device", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.device_id} · {self.status} @ {self.created_at:%Y-%m-%d %H:%M}"


class DeviceConfigVersion(TimestampedModel):
    """A device's configuration as a person stored it: append-only versions.

    For teams that neither render config with Danbyte nor run Oxidized but
    want the running config in the source of truth. Each save (a pasted text
    or an uploaded file) is a new row; nothing edits a row. The newest one
    stands in as the "actual" config for drift (``stored_configs``). Old rows
    go only through the tenant's retention (``prune_stored_configs``), which
    always keeps the newest per device.
    """

    SOURCE_CHOICES = [("upload", "Upload"), ("manual", "Manual")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="device_config_versions"
    )
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, related_name="config_versions"
    )
    #: The configuration text. Running configs carry secrets: the change log
    #: and exports scrub it (core.secret_fields).
    config = models.TextField(blank=True, default="")
    size = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True, default="")
    source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default="manual")
    file_name = models.CharField(max_length=255, blank=True, default="")
    note = models.CharField(max_length=255, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["device", "-created_at"])]

    def __str__(self) -> str:
        when = f"{self.created_at:%Y-%m-%d %H:%M}" if self.created_at else "new"
        return f"Stored config @ {when}"


class NetBoxImportRun(TimestampedModel):
    """One NetBox → Danbyte import, run off the RQ ``low`` queue so the UI can
    poll its progress. Mirrors ``DeployRun``'s job-record shape.

    The NetBox API token is write-only (Fernet-encrypted in ``secrets``) and
    cleared when the run reaches a terminal state - a migration credential
    should not outlive the migration.
    """

    import uuid as _uuid

    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("running", "Running"),
        ("success", "Success"),
        ("failed", "Failed"),
    ]

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="netbox_imports"
    )
    url = models.CharField(max_length=512)
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default="queued"
    )
    dry_run = models.BooleanField(default=True)
    update_existing = models.BooleanField(default=False)
    # Skip TLS verification (self-signed NetBox). Must be persisted: the run
    # executes on a worker, and "test connection worked but the run failed on
    # the cert" was exactly the bug when it wasn't.
    insecure = models.BooleanField(default=False)
    # Download device-type front/rear + floor-plan images from NetBox media.
    # Off by default: it fetches binary files over the same session and adds
    # time, so it's opt-in per run.
    with_images = models.BooleanField(default=False)
    only = models.JSONField(default=list, blank=True)
    skip = models.JSONField(default=list, blank=True)
    # Live progress written by the importer's on_progress hook:
    # {step, total, key, pct, totals:{fetched,created,existed,updated,failed}}.
    progress = models.JSONField(default=dict, blank=True)
    # The importer's final report() dict once finished.
    report = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    # Fernet-encrypted {"token": "..."} - cleared on finish.
    secrets = EncryptedJSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "-created_at"])]

    def __str__(self) -> str:
        return f"NetBox import {self.url} → {self.tenant_id} ({self.status})"


# ─── External system connections (Windows DHCP/DNS + virtualization) ─────────


class IntegrationSettings(SettingsRow):
    """Per-tenant master toggles for the external-sync integrations.

    Everything ships OFF: no nav, no endpoints, no scheduled jobs until the
    operator opts in on Settings → Integrations. Enforcement lives in
    ``integrations.toggles`` (viewset mixin + job-time re-check), not the UI.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField(
        "core.Tenant", on_delete=models.CASCADE, related_name="integration_settings"
    )
    dhcp_sync_enabled = models.BooleanField(default=False)
    dns_sync_enabled = models.BooleanField(default=False)
    # One switch per hypervisor, not one for "virtualization": a site that
    # runs both should be able to stop syncing one of them without touching
    # the other's sources. Upgrades turn both on for anyone who had the old
    # combined switch on, so nothing changes for them.
    virt_proxmox_enabled = models.BooleanField(default=False)
    virt_vcenter_enabled = models.BooleanField(default=False)
    virt_vcloud_enabled = models.BooleanField(default=False, db_default=False)
    virt_datalix_enabled = models.BooleanField(default=False, db_default=False)
    virt_azure_enabled = models.BooleanField(default=False, db_default=False)
    # Agent access (MCP): an assistant reaching this tenant's data with the
    # permissions of the API token it authenticates with. Writes need the
    # second switch as well, so reading can be on with nothing changeable.
    ai_access_enabled = models.BooleanField(default=False)
    ai_writes_enabled = models.BooleanField(default=False)
    # The in-app chat. Separate from agent access because it sends the
    # conversation to whichever model the deployment configured.
    ai_chat_enabled = models.BooleanField(default=False)
    #: Read monitoring status from an existing Zabbix, and later provision it
    #: (#162). Off until an admin turns it on, like every other integration -
    #: and re-checked at job time, so switching it off stops the background
    #: work rather than only hiding the pages.
    zabbix_enabled = models.BooleanField(default=False)
    #: Read device configuration backups from an Oxidized server (#35). Off
    #: until an admin turns it on; the configs themselves stay in Oxidized.
    oxidized_enabled = models.BooleanField(default=False, db_default=False)
    #: Read monitoring status from an existing PRTG. Off until an admin turns
    #: it on, and re-checked at job time like Zabbix.
    prtg_enabled = models.BooleanField(default=False, db_default=False)
    #: Built-in discovery (#451): package inventory over SSH. Off until an
    #: admin turns it on, and only effective while the deployment switch
    #: ``DANBYTE_DISCOVERY_ENABLED`` is on too (``discovery.gate``).
    discovery_enabled = models.BooleanField(default=False, db_default=False)
    #: Read inventory from a ServiceNow instance. Off until an admin turns it
    #: on; Danbyte never writes to ServiceNow.
    servicenow_enabled = models.BooleanField(default=False, db_default=False)
    #: Read devices from a Cisco Catalyst Center. Off until an admin turns it
    #: on; Danbyte never writes to the controller.
    catalyst_enabled = models.BooleanField(default=False, db_default=False)

    class Meta:
        verbose_name_plural = "integration settings"

    def __str__(self) -> str:
        return f"Integration settings · {self.tenant_id}"


class AddressPlacementMixin(models.Model):
    """Where the addresses a connection discovers are allowed to land.

    A sync records an address only when a containing prefix already exists, and
    it used to look for that prefix in the Global VRF alone - so a prefix moved
    into a VRF made its addresses vanish from sync entirely. These two fields
    say which VRF to look in; ``api.vrf_placement`` does the looking.

    The default (``pinned`` + no VRF = Global) is exactly the behaviour that
    shipped before, so an upgrade changes nothing until an operator chooses.
    """

    class Meta:
        abstract = True

    vrf_mode = models.CharField(
        max_length=8, choices=VRF_MODE_CHOICES, default=PINNED,
        help_text="Whether to look outside the chosen VRF when nothing there "
                  "contains a discovered address.",
    )
    vrf = models.ForeignKey(
        "api.VRF",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Routing context for addresses this connection discovers. "
                  "NULL = Global VRF.",
    )
    #: What the last run saw but couldn't record - an address with no
    #: containing prefix, a host with no matching site. Not errors: the sync
    #: succeeded. Bounded on write, since a scheduled run has no toast.
    last_sync_skipped = models.JSONField(default=list, blank=True)

    def record_skipped(self, warnings, *, summary="", cap: int = 20) -> list[str]:
        """Trim a run's skipped notes to something a badge can hold.

        A cluster with no prefixes modelled yet can produce hundreds of these,
        and hundreds of near-identical lines carry no more information than a
        handful. So: the ``summary`` states the count and the remedy once,
        then a deduplicated sample of the individual addresses follows.
        """
        seen: list[str] = []
        for w in warnings:
            if w and w not in seen:
                seen.append(w)
        if len(seen) > cap:
            seen = seen[:cap] + [f"… and {len(seen) - cap} more"]
        self.last_sync_skipped = ([summary] if summary else []) + seen
        return self.last_sync_skipped


class WindowsServerConnection(AddressPlacementMixin, TimestampedModel):
    """One Windows server reached agentlessly over WinRM.

    A single connection can serve both the DHCP and DNS roles (they usually
    live on the same box). The password is Fernet-encrypted at rest and
    write-only through the API. Outbound connects go through the same
    deployment SSRF allowlist as the NetBox importer - an internal host must
    be allow-listed under Settings → Network before Danbyte will talk to it.
    """

    AUTH_CHOICES = [("ntlm", "NTLM"), ("kerberos", "Kerberos")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="windows_connections"
    )
    name = models.CharField(max_length=200)
    host = models.CharField(max_length=255)
    port = models.PositiveIntegerField(default=5985)
    use_tls = models.BooleanField(default=False)
    # Most WinRM-over-HTTPS deployments run self-signed certs; strict
    # verification is the opt-in, mirroring the issue's recommendation.
    verify_ssl = models.BooleanField(default=False)
    auth_mode = models.CharField(max_length=16, choices=AUTH_CHOICES, default="ntlm")
    username = models.CharField(max_length=255)
    # Fernet-encrypted {"password": "..."} - write-only in serializers.
    credentials = EncryptedJSONField(default=dict, blank=True)

    dhcp_enabled = models.BooleanField(default=False)
    dns_enabled = models.BooleanField(default=False)
    poll_interval_minutes = models.PositiveIntegerField(default=5)
    enabled = models.BooleanField(default=True)

    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_sync_status = models.CharField(max_length=16, blank=True, default="")
    last_sync_error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_winconn_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.host})"


class VirtualizationSource(AddressPlacementMixin, TimestampedModel):
    """A hypervisor/cluster API Danbyte syncs virtual machines from.

    ``kind`` picks the client. Credentials are kind-shaped - Proxmox:
    ``{"token_id": "user@realm!name", "secret": "..."}``; vCenter and Cloud
    Director: ``{"username": ..., "password": ...}``; Datalix, whose host is
    fixed: ``{"secret": ...}`` - and write-only through the API. Azure, fixed
    too: ``{"directory_id", "client_id", "secret"}``, of which only the secret
    is write-only.
    """

    KIND_CHOICES = [
        ("proxmox", "Proxmox VE"),
        ("vcenter", "VMware vCenter"),
        ("vcloud", "VMware Cloud Director"),
        ("datalix", "Datalix"),
        ("azure", "Microsoft Azure"),
    ]

    #: How discovered changes reach the inventory. ``auto`` mirrors the
    #: hypervisor (it becomes the source of truth); ``review`` and ``manual``
    #: keep Danbyte the source of truth - nothing changes without a human
    #: accepting it. ``review`` still polls on a schedule to *detect*; ``manual``
    #: only detects when you run a sync by hand.
    MODE_CHOICES = [
        ("auto", "Automatic (mirror)"),
        ("review", "Review (scheduled detect, apply on accept)"),
        ("manual", "Manual (detect on demand, apply on accept)"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="virtualization_sources"
    )
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default="proxmox")
    host = models.CharField(max_length=255)
    port = models.PositiveIntegerField(default=8006)
    verify_ssl = models.BooleanField(default=False)
    credentials = EncryptedJSONField(default=dict, blank=True)

    # Default to review: a fresh connection shouldn't silently reshape the
    # inventory before an operator has seen what it would do.
    sync_mode = models.CharField(max_length=8, choices=MODE_CHOICES, default="review")
    poll_interval_minutes = models.PositiveIntegerField(default=10)
    enabled = models.BooleanField(default=True)
    #: Where a guest goes when no placement rule matches. Blank falls back to
    #: a site named after its datacenter or cluster.
    site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    #: Datalix: the services of the account as last listed, with what was said
    #: about each: ``[{id, name, product, kind, expires, gone, chosen}]``.
    #: ``chosen`` is null until somebody decides. Only chosen ones are read.
    #: Azure keeps its subscriptions in the same form.
    services = models.JSONField(default=list, blank=True, db_default=[])
    #: Datalix and Azure: the shape of the last answers, without their values.
    diagnostics = models.JSONField(default=dict, blank=True, db_default={})
    #: Places no rule and no site answers to, as the last pass saw them:
    #: ``[{scope, name, count}]``. The page asks where each one is.
    unplaced = models.JSONField(default=list, blank=True, db_default=[])
    #: What the last good pass counted.
    last_sync_counts = models.JSONField(default=dict, blank=True, db_default={})

    # Granular sync scope (under the tenant's virtualization master toggle).
    #: Per-disk inventory (VirtualDisk rows) in addition to aggregate disk_gb.
    sync_disks = models.BooleanField(default=True)
    #: CIDRs guest-reported IPs must fall inside to be recorded; empty = all.
    #: The Docker guard (issue #61): a VM running containers reports dozens of
    #: bridge/overlay addresses nobody wants in IPAM - out-of-list addresses
    #: are skipped silently instead of raising unmatched-prefix warnings.
    sync_allowed_networks = models.JSONField(default=list, blank=True)
    #: Virtual switches + networks (port-groups/bridges → VLANs).
    sync_networks = models.BooleanField(default=False)
    # Opt-in (#116): resolve a tagged network's VID against the tenant's own
    # VLANs before minting one in the per-source group - so the network (and,
    # through Prefix.vlan, its prefixes) lands on the operator's VLAN.
    match_existing_vlans = models.BooleanField(default=False)
    #: Map the guest OS onto a Platform. Off by default: it mints rows in a
    #: catalog the operator curates, and a large estate makes a lot of them.
    sync_platforms = models.BooleanField(default=False)
    #: Enrich those host Devices with real hardware - model, vendor, serial -
    #: read over the vSphere SOAP API, which is the only place vCenter exposes
    #: it. Separate from sync_hosts: wanting Device placeholders is not the
    #: same as wanting DeviceTypes minted in a curated catalog.
    sync_host_hardware = models.BooleanField(default=False)
    #: Create the hypervisor's own nodes/hosts as Devices. Off by default:
    #: this writes into the physical inventory, which is the operator's
    #: territory. The site comes from placement rules when they resolve one;
    #: the device type stays theirs - nothing on the wire says what it is.
    sync_hosts = models.BooleanField(default=False)
    #: Copy the hypervisor's MTU onto a VM interface that has none, and treat
    #: a differing MTU as drift. Off makes Danbyte the source of truth for
    #: MTU, for estates that set it by hand (#160). Note that vCenter's VM-NIC
    #: payload carries no MTU at all, so this only bites on Proxmox today.
    sync_vm_interface_mtu = models.BooleanField(default=True)
    #: Ignore powered-off guests. They still count as *present* - a VM that is
    #: merely off must never look missing to auto-prune (#160).
    skip_offline_vms = models.BooleanField(default=False)
    #: Delete a VM that has vanished from the hypervisor. **Off by default:
    #: Danbyte does not delete your records unless you ask it to.** Until this
    #: is turned on a missing VM is kept and flagged, and in review mode it is
    #: still *proposed* for removal - proposing is not deleting (#160).
    auto_prune = models.BooleanField(default=False)
    #: How long a guest must stay missing before Danbyte believes it. 0 acts on
    #: the first pass that does not see it, which turns one flaky API call into
    #: a deleted VM; new sources get a week. Gates the review-mode proposal
    #: too, because approving a deletion a bad poll invented loses the same
    #: data.
    auto_prune_after_days = models.PositiveSmallIntegerField(default=7)

    # ── Cloud Director ───────────────────────────────────────────────────
    #: The API version to ask for. Blank negotiates: Danbyte reads what the
    #: appliance advertises and speaks the newest one it has been tested
    #: against. Pin it only to work around a specific version's behaviour.
    api_version = models.CharField(max_length=16, blank=True, default="", db_default="")
    #: What the last pass actually spoke, so the source page can say whether
    #: this appliance is inside the tested window without another API call.
    api_version_used = models.CharField(
        max_length=16, blank=True, default="", db_default=""
    )
    #: Record a guest's external address as a NAT rule. Off by default: a NAT
    #: rule is operator-facing policy, not inventory, and an estate that
    #: models its edge by hand does not want the sync inventing rules.
    sync_nat = models.BooleanField(default=False, db_default=False)
    #: Azure: give every virtual network a VRF of its own. Off puts them in
    #: the source's VRF, as long as their ranges don't meet there.
    vrf_per_network = models.BooleanField(default=False, db_default=False)
    #: Azure: list the DNS zones of the chosen subscriptions.
    sync_dns = models.BooleanField(default=False, db_default=False)
    #: Mirror the hypervisor's own VM grouping (a vApp) as a
    #: :class:`api.VirtualMachineGroup`. On by default - it writes into a
    #: catalog only the sync owns, and Cloud Director has no structure at all
    #: without it.
    sync_vm_groups = models.BooleanField(default=True, db_default=True)
    #: Import vApp templates as if they were VMs. Off: a template is a golden
    #: image, not a running machine, and an estate with many of them would
    #: double its inventory.
    sync_templates = models.BooleanField(default=False, db_default=False)

    # ── Proxmox SDN ──────────────────────────────────────────────────────
    #: A VNet with exactly two NICs on this source's VMs becomes a cable
    #: between the interfaces of the devices those VMs are. Off by default:
    #: it writes into the cabling, which is the operator's. A cable that is
    #: already there is never changed; a disagreement is reported.
    cables_from_vnets = models.BooleanField(default=False, db_default=False)
    #: The zone a network plan proposes new VNets in.
    vnet_zone = models.CharField(max_length=8, blank=True, default="", db_default="")
    #: How a network plan names a VNet for a cable with none, e.g. ``c{n:04}``
    #: (``n`` is the cable number). Used in the plan only, never written.
    vnet_name_pattern = models.CharField(
        max_length=32, blank=True, default="", db_default=""
    )
    #: Tags a network plan allocates to new VNets, e.g. ``1000-1999``. Blank
    #: proposes no tag (a simple zone).
    vnet_tag_range = models.CharField(
        max_length=32, blank=True, default="", db_default=""
    )

    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_sync_status = models.CharField(max_length=16, blank=True, default="")
    # Everything the last run logged (bounded) - shown on the source page with
    # a copy button, so a user can hand it over without shell access.
    last_sync_log = models.TextField(blank=True, default="")
    last_sync_error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_virtsource_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_kind_display()})"


class VirtPlacementRule(TimestampedModel):
    """Which Site a synced host or VM belongs to, decided by where it sits.

    Operators asked for this as a config string keyed on management IP
    (``192.168.110.* = UA``). Two problems with that: a host's address isn't in
    the sync payload at all, and a site name in a string is a name Danbyte has
    to trust. So a rule matches the hypervisor's own **structure** - datacenter,
    folder, cluster or host name - and points at a real :class:`api.Site`, which
    makes "never invent a Site" a property of the schema rather than a check
    someone has to remember.

    Resolution is **nearest wins**: host beats folder beats cluster beats
    datacenter, and for folders the closest matching ancestor wins, so a rule on
    ``Test site`` covers ``Test site / Linux`` without a rule per subfolder.
    ``weight`` only breaks ties within one level - nobody should have to reason
    about global ordering to override a single machine.
    """

    #: Ordered outermost → innermost. The index is the specificity, so
    #: `SCOPE_ORDER.index(scope)` ranks two matches against each other.
    SCOPE_ORDER = ["datacenter", "cluster", "folder", "host"]
    SCOPE_CHOICES = [
        ("datacenter", "Datacenter"),
        ("cluster", "Cluster"),
        ("folder", "Folder"),
        ("host", "Host"),
        ("ip", "IP address"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(
        VirtualizationSource, on_delete=models.CASCADE,
        related_name="placement_rules",
    )
    scope = models.CharField(max_length=12, choices=SCOPE_CHOICES)
    #: Glob by default (``Lab*``, ``*-DR``) because that is what operators
    #: write; a ``regex:`` prefix opts into a regular expression for the cases
    #: a glob can't express. A folder pattern may match the folder's own name
    #: or its ``/``-joined path.
    pattern = models.CharField(
        max_length=255,
        help_text="Glob such as Lab* or *-DR. Prefix with regex: for a regular "
                  "expression. Folder patterns match the name or the full path.",
    )
    site = models.ForeignKey(
        "api.Site", on_delete=models.CASCADE, related_name="virt_placement_rules"
    )
    location = models.ForeignKey(
        "api.Location", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virt_placement_rules",
        help_text="Optional. Ignored unless it belongs to the site above.",
    )
    #: Tie-break within one scope only.
    weight = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["weight", "pattern"]
        indexes = [models.Index(fields=["source", "scope"])]

    def __str__(self) -> str:
        return f"{self.get_scope_display()} {self.pattern} → {self.site_id}"


# ─── Windows DHCP sync state ──────────────────────────────────────────────────


#: A Windows ClientId is the DHCP client identifier (option 61) printed as
#: dash-separated hex. The option carries up to 255 octets - a MAC, an RFC 4361
#: IAID+DUID, an Infiniband GUID - so "xx-" per octet needs 765 characters.
DHCP_CLIENT_ID_MAX_LENGTH = 255 * 3


class DhcpScope(TimestampedModel):
    """Mirror of one Windows DHCP scope, linked to the Prefix it syncs into.

    The IPAM objects (Prefix / IPRange / IPAddress) stay clean: everything
    DHCP-specific - scope identity, options, lease-sync opt-in - lives here,
    so a synced prefix is an ordinary prefix that happens to have a scope row
    pointing at it.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Null connection = a **local** scope: authored and owned by Danbyte, with
    # no DHCP server behind it (documentation of DHCP space for deployments
    # that don't sync a Windows server). Local scopes carry `tenant` directly;
    # synced scopes ride their connection's tenant.
    connection = models.ForeignKey(
        WindowsServerConnection, on_delete=models.CASCADE,
        related_name="dhcp_scopes", null=True, blank=True,
    )
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="dhcp_scopes",
        null=True, blank=True,
    )
    scope_id = models.CharField(max_length=64)  # Windows scope id, e.g. "10.77.0.0"
    name = models.CharField(max_length=255, blank=True, default="")
    description = models.TextField(blank=True, default="")
    state = models.CharField(max_length=32, blank=True, default="")
    start_range = models.GenericIPAddressField(null=True, blank=True)
    end_range = models.GenericIPAddressField(null=True, blank=True)
    subnet_mask = models.GenericIPAddressField(null=True, blank=True)
    lease_duration = models.CharField(max_length=64, blank=True, default="")
    # [{"option_id": 3, "name": "Router", "value": ["10.77.0.1"]}, …] - kept
    # structured (not flattened) so scope options stay inspectable.
    options = models.JSONField(default=list, blank=True)
    prefix = models.ForeignKey(
        "api.Prefix", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dhcp_scopes",
    )
    # Lease sync is opt-in per scope: leases churn, and syncing them all by
    # default would flood the DB for large scopes.
    lease_sync = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["scope_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "scope_id"], name="uniq_dhcpscope_conn_scope"
            ),
            # Local scopes have no connection - dedupe them per tenant instead
            # (NULL connections are distinct, so the pair above can't).
            models.UniqueConstraint(
                fields=["tenant", "scope_id"],
                condition=models.Q(connection__isnull=True),
                name="uniq_dhcpscope_local_tenant_scope",
            ),
        ]

    @property
    def is_local(self) -> bool:
        return self.connection_id is None

    def __str__(self) -> str:
        return f"{self.scope_id} ({self.name})"


class DhcpExclusion(TimestampedModel):
    """One exclusion range of a scope, linked to the IPRange it created."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scope = models.ForeignKey(
        DhcpScope, on_delete=models.CASCADE, related_name="exclusions"
    )
    start_address = models.GenericIPAddressField()
    end_address = models.GenericIPAddressField()
    ip_range = models.ForeignKey(
        "api.IPRange", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dhcp_exclusions",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["scope", "start_address", "end_address"],
                name="uniq_dhcpexcl_scope_range",
            )
        ]

    def __str__(self) -> str:
        return f"{self.start_address}–{self.end_address}"


class DhcpReservation(TimestampedModel):
    """One DHCP reservation, mirrored from - or pushed to - the server.

    ``managed`` marks rows Danbyte owns (created/edited here and pushed out);
    on those, a change made directly in the Windows console is recorded as
    ``drift`` for review instead of being silently adopted or overwritten.
    """

    DRIFT_CHOICES = [
        ("", "In sync"),
        ("modified", "Modified on server"),
        ("missing", "Missing on server"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scope = models.ForeignKey(
        DhcpScope, on_delete=models.CASCADE, related_name="reservations"
    )
    ip = models.GenericIPAddressField()
    mac = models.CharField(max_length=DHCP_CLIENT_ID_MAX_LENGTH, blank=True, default="")
    name = models.CharField(max_length=255, blank=True, default="")
    description = models.TextField(blank=True, default="")
    ip_address = models.ForeignKey(
        "api.IPAddress", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dhcp_reservations",
    )
    managed = models.BooleanField(default=False)
    drift = models.CharField(
        max_length=16, choices=DRIFT_CHOICES, blank=True, default=""
    )
    # {"field": {"danbyte": …, "server": …}} for the drift-review UI.
    drift_detail = models.JSONField(default=dict, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["ip"]
        constraints = [
            models.UniqueConstraint(
                fields=["scope", "ip"], name="uniq_dhcpres_scope_ip"
            )
        ]

    def __str__(self) -> str:
        return f"{self.ip} → {self.mac}"


class DhcpLease(TimestampedModel):
    """A synced lease (only for scopes with lease sync switched on)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scope = models.ForeignKey(
        DhcpScope, on_delete=models.CASCADE, related_name="leases"
    )
    ip = models.GenericIPAddressField()
    mac = models.CharField(max_length=DHCP_CLIENT_ID_MAX_LENGTH, blank=True, default="")
    hostname = models.CharField(max_length=255, blank=True, default="")
    address_state = models.CharField(max_length=32, blank=True, default="")
    expires_at = models.DateTimeField(null=True, blank=True)
    ip_address = models.ForeignKey(
        "api.IPAddress", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dhcp_leases",
    )
    # True when the sync created the IPAddress row itself - only those are
    # cleaned up again when the lease disappears; rows an operator already had
    # (or has since edited) are never deleted by lease churn.
    created_ip = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["ip"]
        constraints = [
            models.UniqueConstraint(
                fields=["scope", "ip"], name="uniq_dhcplease_scope_ip"
            )
        ]

    def __str__(self) -> str:
        return f"{self.ip} lease → {self.mac}"


# ─── DNS: zones of Windows servers and Azure, and Danbyte's own ───────────────


class DnsZone(TimestampedModel):
    """One DNS zone: of a Windows server (``connection``), of an Azure source
    (``source``), or Danbyte's own (neither). Zones are always *listed*; record
    reconciliation is opt-in per zone via ``sync`` (AD deployments carry
    system zones nobody wants reconciled).

    An Azure zone carries its tenant like a local one, so whatever scopes a
    zone by tenant is right for it. Ask :attr:`is_local`, never "has it no
    connection", for whether Danbyte owns what is in it."""

    PUBLIC, PRIVATE = "Public", "Private"  # ``zone_type`` of an Azure zone

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Null connection = a **local** zone: authored and owned by Danbyte with
    # no DNS backend behind it. Local zones carry `tenant` directly; synced
    # zones ride their connection's tenant (mirrors DhcpScope's bimodal
    # pattern). DNS/DHCP are first-class IPAM features - the Windows sync is
    # an optional integration on top, never a gate on authoring.
    connection = models.ForeignKey(
        WindowsServerConnection, on_delete=models.CASCADE,
        related_name="dns_zones", null=True, blank=True,
    )
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="local_dns_zones",
        null=True, blank=True,
    )
    source = models.ForeignKey(
        VirtualizationSource, on_delete=models.CASCADE,
        related_name="dns_zones", null=True, blank=True,
    )
    #: Azure: the zone's resource id, in lowercase. Two resource groups can
    #: each have a private zone of the same name.
    ext_id = models.CharField(max_length=1024, blank=True, default="", db_default="")
    #: Azure, private zones: the virtual networks it is linked to, as
    #: ``[{key, name, registration}]``; ``key`` is ``VirtNetwork.ext_key``.
    links = models.JSONField(default=list, blank=True, db_default=[])
    #: Azure: the first pass that did not see it. Empty again when it is back.
    missing_since = models.DateTimeField(null=True, blank=True)
    name = models.CharField(max_length=255)
    zone_type = models.CharField(max_length=32, blank=True, default="")
    is_reverse = models.BooleanField(default=False)
    sync = models.BooleanField(default=False)
    # Opt-in: when reconciling, create an IPAddress for any record whose
    # address isn't in IPAM yet (only where a containing prefix exists). Off by
    # default - zero-prefilled-data means importing is a deliberate choice.
    auto_create = models.BooleanField(default=False)
    # Authored in Danbyte (not mirrored from a server). Managed zones are never
    # pruned by sync - Danbyte is their source of truth. Mirrors DnsRecord.managed.
    managed = models.BooleanField(default=False)
    record_count = models.PositiveIntegerField(default=0)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "name"], name="uniq_dnszone_conn_name"
            ),
            models.UniqueConstraint(
                fields=["source", "ext_id"], name="uniq_dnszone_source_ext_id",
                condition=models.Q(source__isnull=False),
            ),
            models.CheckConstraint(
                condition=models.Q(source__isnull=True)
                | models.Q(connection__isnull=True, tenant__isnull=False),
                name="dnszone_azure_has_tenant",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_local(self) -> bool:
        """Danbyte's own: no server and no Azure behind it."""
        return self.connection_id is None and self.source_id is None

    @property
    def azure_state(self) -> str:
        """``read``, ``gone`` from Azure, or ``off``: no longer read. "" for a
        zone that isn't Azure's."""
        if self.source_id is None:
            return ""
        source, subscription = self.source, self.ext_id.split("/")[2:3]
        chosen = {s["id"] for s in source.services if s.get("chosen")}
        if not (source.enabled and source.sync_dns and chosen.issuperset(subscription)):
            return "off"
        return "gone" if self.missing_since else "read"


class DnsDrift(TimestampedModel):
    """A disagreement between a zone's records and an IP's DNS name.

    ``mismatch``: the record for this IP names something else than the IP's
    ``dns_name``. ``missing_record``: the IP carries a name inside this zone
    but the zone has no record for it. Rows are recomputed on every sync and
    resolved by the operator (accept the server / push Danbyte's version) -
    never auto-applied.
    """

    KIND_CHOICES = [
        ("mismatch", "Name differs"),
        ("missing_record", "No record on server"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    zone = models.ForeignKey(DnsZone, on_delete=models.CASCADE, related_name="drifts")
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    record_type = models.CharField(max_length=8, blank=True, default="")  # A/AAAA/PTR
    ip = models.GenericIPAddressField()
    ip_address = models.ForeignKey(
        "api.IPAddress", on_delete=models.CASCADE, related_name="dns_drifts"
    )
    danbyte_name = models.CharField(max_length=255, blank=True, default="")
    server_name = models.CharField(max_length=255, blank=True, default="")
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["ip"]
        constraints = [
            models.UniqueConstraint(
                # One address can be in two VRFs, each with its own row.
                fields=["zone", "ip", "record_type", "ip_address"],
                name="uniq_dnsdrift_zone_ip_type_row",
            )
        ]

    def __str__(self) -> str:
        return f"{self.ip}: {self.danbyte_name!r} vs {self.server_name!r}"


# ─── Virtualization sync state ────────────────────────────────────────────────


class VirtGuest(TimestampedModel):
    """One hypervisor guest, linked to the VirtualMachine it syncs into.

    ``created_vm`` marks VMs the sync minted itself - only those are removed
    again when the guest disappears from the hypervisor; VMs an operator
    already had are adopted and never deleted by sync.
    """

    KIND_CHOICES = [("qemu", "QEMU"), ("lxc", "LXC"), ("vmware", "VMware VM"),
                    ("dedi", "Dedicated server"), ("azure", "Azure VM")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(
        VirtualizationSource, on_delete=models.CASCADE, related_name="guests"
    )
    # Proxmox: the integer VMID. vCenter: the numeric part of the VM MoRef
    # (``vm-1023`` → ``1023``), which is stable for the VM's lifetime.
    # NULL on a hypervisor that has no integer id of its own - see ext_id.
    vmid = models.PositiveIntegerField(null=True, blank=True)
    #: Identity for a hypervisor that keys guests by string. Cloud Director
    #: has only a UUID URN, and hashing one into ``vmid`` would not fit: the
    #: field is 31 bits, so a few thousand guests is a real collision risk.
    #: Blank on Proxmox and vCenter, which keep using ``vmid``.
    ext_id = models.CharField(max_length=128, blank=True, default="", db_default="")
    node = models.CharField(max_length=128, blank=True, default="")
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default="qemu")
    vm = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virt_guests",
    )
    created_vm = models.BooleanField(default=False)
    #: A dedicated server is a device, not a VM. Never deleted by sync.
    device = models.ForeignKey(
        "api.Device", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virt_guests",
    )
    power_state = models.CharField(max_length=16, blank=True, default="")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    #: Where it sits, by every name a placement rule may use, as last read:
    #: :meth:`integrations.placement.PlacementPath.stored`.
    place = models.JSONField(default=dict, blank=True, db_default={})
    #: What the provider's own page says about a rented server, for the VM's or
    #: device's *At Datalix* card. Not in the change log: it is their record.
    facts = models.JSONField(default=dict, blank=True, db_default={})
    #: First pass that did not see this guest. Cleared the moment it comes
    #: back, so a hypervisor blip does not eat into the prune delay.
    missing_since = models.DateTimeField(null=True, blank=True)
    #: The NICs the hypervisor reported on the last pass, as
    #: ``[{key, name, mac, bridge, tag}]``. What a network plan compares
    #: against: the VM interface keeps Danbyte's intent, this keeps the wire.
    nics = models.JSONField(default=list, blank=True, db_default=[])

    class Meta:
        ordering = ["vmid", "ext_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "vmid"], name="uniq_virtguest_source_vmid"
            ),
            # Conditional so the blank default on the integer-keyed
            # hypervisors does not collapse every guest into one row.
            models.UniqueConstraint(
                fields=["source", "ext_id"],
                condition=~models.Q(ext_id=""),
                name="uniq_virtguest_source_ext_id",
            ),
        ]

    def key(self):
        """Whichever identity this hypervisor keys the guest by."""
        return self.ext_id or self.vmid

    def __str__(self) -> str:
        return f"{self.kind}/{self.key()} on {self.node}"


class VirtChange(TimestampedModel):
    """A discovered difference between the hypervisor and Danbyte's inventory,
    awaiting a human decision (review/manual modes) - the review inbox.

    In ``auto`` mode changes are applied straight away and no rows land here.
    In ``review``/``manual`` mode each detected difference is recorded once and
    resolved by **accept** (apply it) or **ignore** (dismiss until it changes
    again), so Danbyte stays the source of truth.
    """

    KIND_CHOICES = [
        ("new_guest", "New VM on hypervisor"),
        ("spec_change", "Specs changed"),
        ("removed_guest", "VM removed from hypervisor"),
        ("iface_extra", "Interface not on hypervisor"),
        ("iface_change", "Interface fields differ"),
        # A provider's dedicated servers and the networks it assigns (Datalix).
        ("new_device", "New server"),
        ("match_device", "Which device is it?"),
        ("new_prefix", "New network"),
        ("gone", "No longer at the provider"),
        # An Azure virtual network whose range is in Danbyte already.
        ("match_prefix", "Is it the same network?"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(
        VirtualizationSource, on_delete=models.CASCADE, related_name="changes"
    )
    guest = models.ForeignKey(
        VirtGuest, on_delete=models.CASCADE, null=True, blank=True, related_name="changes"
    )
    #: Set instead of ``guest`` when the change is about an Azure network.
    network = models.ForeignKey(
        "VirtNetwork", on_delete=models.CASCADE, null=True, blank=True, related_name="changes"
    )
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    vm = models.ForeignKey(
        "api.VirtualMachine", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virt_changes",
    )
    device = models.ForeignKey(
        "api.Device", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virt_changes",
    )
    # For new_guest: the proposed VM attributes. For spec_change:
    # {field: {"danbyte": …, "hypervisor": …}}. For removed_guest: {}.
    detail = models.JSONField(default=dict, blank=True)
    # Dismissed by the operator: kept (so detection doesn't re-raise it) but
    # hidden from the default inbox until it's accepted or the guest goes away.
    ignored = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["kind", "guest__vmid", "guest__ext_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["guest", "kind"], name="uniq_virtchange_guest_kind"
            ),
            models.UniqueConstraint(
                fields=["network", "kind"], name="uniq_virtchange_network_kind"
            ),
            models.CheckConstraint(
                condition=models.Q(guest__isnull=False, network__isnull=True)
                | models.Q(guest__isnull=True, network__isnull=False),
                name="virtchange_guest_or_network",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} · {self.guest_id or self.network_id}"


class VirtNetwork(TimestampedModel):
    """Maps one hypervisor network - a vCenter port-group or a Proxmox bridge
    (optionally with a VLAN tag) - to the :class:`api.VLAN` it reconciles into,
    mirroring how :class:`DhcpScope` links to a Prefix. Danbyte's VLAN stays the
    source of truth; ``created_vlan`` marks VLANs the sync minted so only those
    are pruned. Optionally records the owning virtual switch."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(
        VirtualizationSource, on_delete=models.CASCADE, related_name="networks"
    )
    # Stable key: port-group MoRef (vCenter) or "bridge[:tag]" (Proxmox).
    ext_key = models.CharField(max_length=255)
    name = models.CharField(max_length=255, blank=True, default="")
    vlan = models.ForeignKey(
        "api.VLAN", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virt_networks",
    )
    vswitch = models.ForeignKey(
        "api.VirtualSwitch", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virt_networks",
    )
    # A vSwitch trunks many VLANs and the routing domain follows the segment,
    # so the port-group is the finer - and usually the correct - place to say
    # which VRF its addresses live in. NULL = follow the switch, then the
    # source. PROTECT (not SET_NULL like the links above) because this is
    # operator policy: silently reverting it to "follow the source" is the
    # class of quiet misplacement this whole feature exists to remove.
    vrf = models.ForeignKey(
        "api.VRF", on_delete=models.PROTECT, null=True, blank=True,
        related_name="virt_networks",
        help_text="Routing context for addresses on this network. Leave empty "
                  "to follow the virtual switch, then the sync source.",
    )
    created_vlan = models.BooleanField(default=False)
    #: Proxmox SDN: the zone this VNet is in. Blank for a bridge or port group.
    sdn_zone = models.CharField(max_length=8, blank=True, default="", db_default="")
    #: The VNet's alias, as Proxmox reports it.
    sdn_alias = models.CharField(max_length=255, blank=True, default="", db_default="")
    #: The VNet's tag: a VLAN id in a vlan zone, a VNI in a vxlan/evpn zone.
    sdn_tag = models.PositiveIntegerField(null=True, blank=True)
    #: Azure: where the virtual network is and what it is peered with, as last
    #: read: ``{region, subscription, subscription_name, group, spaces, peers}``.
    facts = models.JSONField(default=dict, blank=True, db_default={})
    #: Azure, the row of the public addresses only: the DNS name the sync set
    #: last on each address, ``{address id: name}``. Says whose a name is.
    dns_names = models.JSONField(default=dict, blank=True, db_default={}, editable=False)
    #: Azure: the first pass that did not see it. Empty again when it is back.
    missing_since = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name", "ext_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "ext_key"], name="uniq_virtnetwork_source_key"
            )
        ]

    def __str__(self) -> str:
        return self.name or self.ext_key


class VirtPrefixLink(TimestampedModel):
    """Which prefix a range of an Azure virtual network is.

    An address of a network card goes into the prefix linked to its subnet and
    nowhere else, so two networks with the same range can't be mixed up. The
    prefix may move to another VRF; the link stays. ``created_prefix`` marks a
    prefix the sync made: only those are ever changed by it, and none deleted.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    network = models.ForeignKey(
        VirtNetwork, on_delete=models.CASCADE, related_name="prefix_links"
    )
    #: ``<subnet>|<range>``, ``|<range>`` for address space, or the id of a
    #: public address.
    ext_key = models.CharField(max_length=160)
    prefix = models.ForeignKey(
        "api.Prefix", on_delete=models.CASCADE, related_name="virt_prefix_links"
    )
    created_prefix = models.BooleanField(default=False)
    #: A public address the sync added. Blank for one that was there.
    address = models.ForeignKey(
        "api.IPAddress", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["network", "ext_key"], name="uniq_virtprefixlink_network_key"
            )
        ]

    def __str__(self) -> str:
        return f"{self.ext_key} is {self.prefix_id}"


class VirtNetworkLink(TimestampedModel):
    """Which VM interface sits on which synced network - stated directly.

    Before this, the VM page inferred connections through a shared VLAN, and
    vCenter never supplies a VLAN on the NIC (it lives on the port group), so
    every vCenter VM looked unmapped even with networks syncing (#46). The
    hypervisor states the NIC-to-port-group relation outright; record it
    rather than reconstruct it.

    Pure sync bookkeeping like the ``created_*`` flags: refreshed each pass,
    pruned when the hypervisor stops reporting it, never operator data - so
    not audited.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    network = models.ForeignKey(
        VirtNetwork, on_delete=models.CASCADE, related_name="links"
    )
    vm_interface = models.ForeignKey(
        "api.VMInterface", on_delete=models.CASCADE,
        related_name="virt_network_links",
    )
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["network", "vm_interface"],
                name="uniq_virtnetworklink_network_iface",
            )
        ]

    def __str__(self) -> str:
        return f"{self.vm_interface_id} on {self.network_id}"


class VirtCableLink(TimestampedModel):
    """A cable the sync knows from a Proxmox SDN VNet.

    ``created_cable`` marks cables the sync made itself, from a VNet with
    exactly two NICs; an operator's cable that already matched is recorded
    with it off. Sync bookkeeping, refreshed each pass, never operator data.
    The sync never deletes or changes a cable through this row.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(
        VirtualizationSource, on_delete=models.CASCADE, related_name="cable_links"
    )
    cable = models.ForeignKey(
        "api.Cable", on_delete=models.CASCADE, related_name="virt_cable_links"
    )
    vnet = models.CharField(max_length=8)
    created_cable = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "cable"], name="uniq_virtcablelink_source_cable"
            )
        ]

    def __str__(self) -> str:
        return f"{self.vnet} -> {self.cable_id}"


class VirtNatLink(TimestampedModel):
    """Which NAT rule the sync wrote for which guest interface.

    :class:`api.NATRule` has no natural key and no ``created_*`` flag, so on
    the next pass the sync could neither find the rule it wrote nor tell it
    apart from one an operator typed. This row is that memory: find by
    ``ext_key``, and prune only what ``created_rule`` says Danbyte minted.

    Pure sync bookkeeping like :class:`VirtNetworkLink` - refreshed each pass,
    never operator data, so not audited.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(
        VirtualizationSource, on_delete=models.CASCADE, related_name="nat_links"
    )
    #: ``"<guest identity>:<nic index>"`` - stable across a rename, which an
    #: address pair is not.
    ext_key = models.CharField(max_length=160)
    rule = models.ForeignKey(
        "api.NATRule", on_delete=models.CASCADE, related_name="virt_nat_links"
    )
    #: False when the sync adopted a rule the operator already had, which is
    #: then never pruned.
    created_rule = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "ext_key"], name="uniq_virtnatlink_source_key"
            )
        ]

    def __str__(self) -> str:
        return f"{self.ext_key} \u2192 {self.rule_id}"


class DnsRecord(TimestampedModel):
    """An address record (A/AAAA/PTR) mirrored from a reconciled DNS zone,
    linked to the IPAddress it concerns.

    Persisted so DNS data is queryable from IPAM (the prefix and IP pages) and
    presentable as a real table - without a live WinRM call per view. Only
    reconciled (``sync=True``) zones populate records; the set is bounded and
    stable, and rows are pruned each sync like drift. High-churn, so it is
    RBAC-registered but deliberately **not** audited.
    """

    RTYPE_CHOICES = [
        ("A", "A"), ("AAAA", "AAAA"), ("CNAME", "CNAME"), ("MX", "MX"),
        ("TXT", "TXT"), ("NS", "NS"), ("SRV", "SRV"), ("PTR", "PTR"),
        ("CAA", "CAA"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    zone = models.ForeignKey(
        DnsZone, on_delete=models.CASCADE, related_name="records"
    )
    name = models.CharField(max_length=255)  # FQDN
    record_type = models.CharField(max_length=8, choices=RTYPE_CHOICES)
    data = models.CharField(max_length=255)  # value: IP, target, "10 mail…", text
    # Only address records (A/AAAA/PTR) carry an IP; nullable for other types.
    ip = models.GenericIPAddressField(null=True, blank=True)
    ip_address = models.ForeignKey(
        "api.IPAddress", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dns_records",
    )
    #: Azure: why ``ip_address`` is empty, when it isn't just that the address
    #: is not in Danbyte.
    UNLINKED_CHOICES = [
        ("several", "In several VRFs"),
        ("waiting", "Its virtual network isn't in Danbyte yet"),
        ("no_vrf", "VRF not known"),
    ]
    unlinked = models.CharField(
        max_length=8, choices=UNLINKED_CHOICES, blank=True, default="", db_default="")
    #: Azure: the virtual network that registered the record by itself, as
    #: ``dns_key`` in ``VirtNetwork.facts``. It says in which VRF the address is.
    network = models.CharField(max_length=255, blank=True, default="", db_default="")
    ttl = models.CharField(max_length=32, blank=True, default="")
    # Authored in Danbyte (the source of truth) rather than mirrored from a
    # Windows server. Managed records are user-editable and are NEVER pruned by
    # the sync (which only owns the records it observed).
    managed = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["zone", "ip"]),
            models.Index(fields=["ip_address"]),
            # A name page looks records up by name across every zone, and the
            # zone-prefixed index above can't serve that.
            models.Index(fields=["name"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["zone", "name", "record_type", "data"],
                name="uniq_dnsrecord_zone_name_type_data",
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} {self.record_type} {self.data}"


class ServiceNowConnection(AddressPlacementMixin, TimestampedModel):
    """A ServiceNow instance Danbyte reads from. Never written to.

    ``instance`` is the bare host name (``dev12345.service-now.com``); the
    scheme is always https. Credentials depend on ``auth_kind`` - OAuth:
    ``{"client_id": ..., "client_secret": ...}``, basic: ``{"username": ...,
    "password": ...}`` - and are write-only through the API.
    """

    AUTH_CHOICES = [
        ("oauth", "OAuth client credentials"),
        ("basic", "Username and password"),
    ]
    #: The same three modes as :class:`VirtualizationSource`.
    MODE_CHOICES = [
        ("review", "Review"),
        ("auto", "Automatic"),
        ("manual", "Manual"),
    ]
    #: ``partial``: signed in, but some tables could not be read.
    TEST_CHOICES = [
        ("ok", "OK"),
        ("partial", "Partial"),
        ("failed", "Failed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="servicenow_connections"
    )
    name = models.CharField(max_length=200)
    instance = models.CharField(max_length=253)
    auth_kind = models.CharField(max_length=8, choices=AUTH_CHOICES, default="oauth")
    credentials = EncryptedJSONField(default=dict, blank=True)
    verify_ssl = models.BooleanField(default=True)
    sync_mode = models.CharField(max_length=8, choices=MODE_CHOICES, default="review")
    enabled = models.BooleanField(default=True)

    last_test_at = models.DateTimeField(null=True, blank=True)
    last_test_status = models.CharField(
        max_length=8, choices=TEST_CHOICES, blank=True, default=""
    )
    last_test_error = models.TextField(blank=True, default="")
    #: One entry per table the last test tried (``servicenow_client.TableCheck``).
    last_test_tables = models.JSONField(default=list, blank=True)

    # ── import (integrations.servicenow_sync) ────────────────────────
    vrf_mode = models.CharField(
        max_length=8, choices=VRF_MODE_CHOICES, default=PINNED, db_default=PINNED,
        help_text="Whether to look outside the chosen VRF for a record's address.",
    )
    last_sync_skipped = models.JSONField(default=list, blank=True, db_default=[])
    #: When the guided setup was finished; nothing is imported before that.
    setup_at = models.DateTimeField(null=True, blank=True)
    #: The CI tables to read: ``[{"table", "label", "role"}]``; ``role`` is the
    #: id of the role new devices of that table get, or None.
    import_tables = models.JSONField(default=list, blank=True, db_default=[])
    #: The hardware asset model categories to read from ``alm_hardware``:
    #: ``[{"sys_id", "name", "ci_class"}]``. Empty: assets are not read.
    import_assets = models.JSONField(default=list, blank=True, db_default=[])
    poll_interval_minutes = models.PositiveIntegerField(default=60, db_default=60)
    #: Days a record may be missing before that is raised for review.
    grace_days = models.PositiveSmallIntegerField(default=7, db_default=7)

    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_sync_status = models.CharField(
        max_length=8, choices=[("ok", "OK"), ("failed", "Failed")],
        blank=True, default="", db_default="",
    )
    last_sync_error = models.TextField(blank=True, default="", db_default="")
    #: ``{"full", "complete", "read", "hidden", "new", "link", ...}`` of the
    #: last run that ended without an error.
    last_sync_counts = models.JSONField(default=dict, blank=True, db_default={})
    #: Models no device type matches: ``[{"manufacturer", "model", "count"}]``,
    #: from the last full pass.
    unmatched_models = models.JSONField(default=list, blank=True, db_default=[])
    #: Start of the last full pass that ended without an error. Null: the next
    #: run is a first one - it reads everything and only proposes.
    last_full_at = models.DateTimeField(null=True, blank=True)
    #: Start of the last pass of either kind that ended without an error.
    synced_through = models.DateTimeField(null=True, blank=True)
    #: Set while a run is queued or going, cleared when it ends.
    queued_at = models.DateTimeField(null=True, blank=True)
    #: Not before this: ServiceNow's request limit was reached, or the setup
    #: was saved without a run.
    retry_at = models.DateTimeField(null=True, blank=True)
    #: Whether the last setup save asked for a run. A run the save stopped
    #: starts again under the new setup only then.
    setup_sync = models.BooleanField(default=True, db_default=True)
    #: Custom fields the last setup made, ``[{id, name}]``: the next run's
    #: record lists them, then this is cleared.
    setup_made = models.JSONField(default=list, blank=True, db_default=[])

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_servicenow_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class ServiceNowLocationMap(TimestampedModel):
    """A ServiceNow location that is a site. Records in it, or in a location
    below it, are at that site.

    ``create`` without a ``site``: the operator asked for a site to be made
    from it, and that is waiting in the review list.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="servicenow_locations"
    )
    connection = models.ForeignKey(
        ServiceNowConnection, on_delete=models.CASCADE, related_name="location_maps"
    )
    sys_id = models.CharField(max_length=32)
    name = models.CharField(max_length=255)
    site = models.ForeignKey(
        "api.Site", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    create = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "sys_id"], name="uniq_servicenow_location"
            )
        ]

    def __str__(self) -> str:
        return self.name


class ServiceNowFieldMap(TimestampedModel):
    """Who is right about one device field when both sides have a value.
    A field without a row keeps Danbyte's value."""

    KEEP = "danbyte"
    TAKE = "servicenow"
    MERGE = "merge"
    RULE_CHOICES = [
        (KEEP, "Keep Danbyte"),
        (TAKE, "Use ServiceNow"),
        (MERGE, "Merge"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="servicenow_fields"
    )
    connection = models.ForeignKey(
        ServiceNowConnection, on_delete=models.CASCADE, related_name="field_maps"
    )
    #: A key of ``servicenow_fields.FIELDS``.
    field = models.CharField(max_length=64)
    rule = models.CharField(max_length=10, choices=RULE_CHOICES, default=KEEP)

    class Meta:
        ordering = ["field"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "field"], name="uniq_servicenow_field"
            )
        ]

    def __str__(self) -> str:
        return f"{self.field}: {self.get_rule_display()}"


class ServiceNowColumnMap(TimestampedModel):
    """A ServiceNow column brought over into a device custom field, or into
    a tag when ``custom_field`` is null.

    ``rule`` says who is right when both sides have a value, as for the
    device fields. ``new_choices`` are values a run met that are no choice
    of the field yet: the Fields step proposes them. ``tag_prefix`` goes in
    front of a tag's name.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="servicenow_columns"
    )
    connection = models.ForeignKey(
        ServiceNowConnection, on_delete=models.CASCADE, related_name="column_maps"
    )
    column = models.CharField(max_length=160)
    #: ServiceNow's label of the column.
    label = models.CharField(max_length=128, blank=True, default="")
    custom_field = models.ForeignKey(
        "customization.CustomField", on_delete=models.CASCADE, related_name="+",
        null=True, blank=True,
    )
    rule = models.CharField(
        max_length=10, choices=ServiceNowFieldMap.RULE_CHOICES,
        default=ServiceNowFieldMap.KEEP,
    )
    new_choices = models.JSONField(default=list, blank=True)
    tag_prefix = models.CharField(max_length=40, blank=True, default="", db_default="")

    class Meta:
        ordering = ["column"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "column"], name="uniq_servicenow_column"
            ),
            models.UniqueConstraint(
                fields=["connection", "custom_field"], name="uniq_servicenow_column_field"
            ),
        ]

    def __str__(self) -> str:
        return self.label or self.column


class ServiceNowLink(TimestampedModel):
    """Which device a ServiceNow record is.

    ``device`` is null once the device was deleted in Danbyte: the record is
    then proposed as new, but never added again by itself.
    """

    MATCH_CHOICES = [
        ("serial", "Serial number"),
        ("asset_tag", "Asset tag"),
        ("name", "Name and site"),
        ("manual", "Chosen"),
        ("created", "Created"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="servicenow_links"
    )
    connection = models.ForeignKey(
        ServiceNowConnection, on_delete=models.CASCADE, related_name="links"
    )
    sys_id = models.CharField(max_length=32)
    #: The chosen table the record was read through.
    table = models.CharField(max_length=80)
    name = models.CharField(max_length=255, blank=True, default="")
    device = models.ForeignKey(
        "api.Device", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="servicenow_links",
    )
    matched_by = models.CharField(
        max_length=10, choices=MATCH_CHOICES, blank=True, default=""
    )
    #: ``{field: ServiceNow's value}`` where Danbyte's value was chosen. The
    #: difference stays quiet until ServiceNow's value is another one.
    kept = models.JSONField(default=dict, blank=True)
    #: ``{column: tag name}``: the tag each tag column last put on the device.
    #: Only those are ever swapped; tags added by hand stay.
    tags = models.JSONField(default=dict, blank=True, db_default={})
    last_seen_at = models.DateTimeField(null=True, blank=True)
    missing_since = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "sys_id"], name="uniq_servicenow_link_record"
            ),
            models.UniqueConstraint(
                fields=["connection", "device"], name="uniq_servicenow_link_device",
                condition=models.Q(device__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return self.name or self.sys_id


class ServiceNowAsset(TimestampedModel):
    """Which device or stock item a ServiceNow hardware asset is.

    Apart from :class:`ServiceNowLink`, because an asset and its CI are two
    records of one device. ``state`` is the asset state last applied. Both
    sides null: what it stood for was deleted in Danbyte, and the asset is
    never added again by itself.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="servicenow_assets"
    )
    connection = models.ForeignKey(
        ServiceNowConnection, on_delete=models.CASCADE, related_name="assets"
    )
    sys_id = models.CharField(max_length=32)
    name = models.CharField(max_length=255, blank=True, default="")
    device = models.ForeignKey(
        "api.Device", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="servicenow_assets",
    )
    item = models.ForeignKey(
        "api.InventoryItem", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="servicenow_assets",
    )
    state = models.CharField(max_length=16, blank=True, default="")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    missing_since = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "sys_id"], name="uniq_servicenow_asset_record"
            ),
            models.UniqueConstraint(
                fields=["connection", "device"], name="uniq_servicenow_asset_device",
                condition=models.Q(device__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["connection", "item"], name="uniq_servicenow_asset_item",
                condition=models.Q(item__isnull=False),
            ),
        ]

    #: The table every asset is read from; a missing one is queued with it.
    table = "alm_hardware"

    def __str__(self) -> str:
        return self.name or self.sys_id


class ServiceNowChange(TimestampedModel):
    """One proposal for one ServiceNow record, waiting for a person. Accepting
    it deletes it; a pass drops it when it no longer holds."""

    SITE = "site"
    NEW = "new"
    LINK = "link"
    UPDATE = "update"
    AMBIGUOUS = "ambiguous"
    MISSING = "missing"
    KIND_CHOICES = [
        (SITE, "New site"),
        (NEW, "New device"),
        (LINK, "Matched"),
        (UPDATE, "Changed"),
        (AMBIGUOUS, "Unclear match"),
        (MISSING, "Missing"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="servicenow_changes"
    )
    connection = models.ForeignKey(
        ServiceNowConnection, on_delete=models.CASCADE, related_name="changes"
    )
    sys_id = models.CharField(max_length=32)
    table = models.CharField(max_length=80)
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, null=True, blank=True,
        related_name="servicenow_changes",
    )
    #: Where a new device would go. Also what scopes the row by site.
    site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    #: See ``servicenow_plan`` for what each kind holds.
    detail = models.JSONField(default=dict, blank=True)
    #: Digest of the ServiceNow values the proposal rests on.
    fingerprint = models.CharField(max_length=64, blank=True, default="")
    #: A person has to choose something first; bulk accept skips it.
    needs_choice = models.BooleanField(default=False)
    #: Raised by a first run: Automatic leaves it for a person.
    held = models.BooleanField(default=False)
    ignored = models.BooleanField(default=False)
    #: Why the last attempt to accept it failed.
    error = models.TextField(blank=True, default="")
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "sys_id"], name="uniq_servicenow_change_record"
            )
        ]
        indexes = [
            models.Index(fields=["connection", "ignored", "kind", "name"],
                         name="servicenow_change_queue"),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.name}"


class ServiceNowRun(TimestampedModel):
    """One run of one connection, kept as a short record: when, how it
    ended, what it counted and made, and what it could not match. Written by
    the run itself; a log, not an edit, so it stays out of the change log.
    The newest :data:`servicenow_runs.KEEP` per connection are kept."""

    RUNNING = "running"
    OK = "ok"
    FAILED = "failed"
    STOPPED = "stopped"
    STATE_CHOICES = [
        (RUNNING, "Running"),
        (OK, "OK"),
        (FAILED, "Failed"),
        (STOPPED, "Stopped"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="servicenow_runs"
    )
    connection = models.ForeignKey(
        ServiceNowConnection, on_delete=models.CASCADE, related_name="runs"
    )
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    state = models.CharField(
        max_length=8, choices=STATE_CHOICES, default=RUNNING, db_default=RUNNING)
    full = models.BooleanField(default=False, db_default=False)
    #: Devices the run made (Automatic mode), records it applied to devices,
    #: records it skipped, and proposals open when it ended.
    created = models.PositiveIntegerField(default=0, db_default=0)
    updated = models.PositiveIntegerField(default=0, db_default=0)
    skipped = models.PositiveIntegerField(default=0, db_default=0)
    waiting = models.PositiveIntegerField(default=0, db_default=0)
    #: ``{"sites": [{id, name}], "custom_fields": [...], "tags": [...]}``, capped.
    made = models.JSONField(default=dict, blank=True, db_default={})
    #: ``[{sys_id, name, table, reason}]``: records it could not match, capped.
    unmatched = models.JSONField(default=list, blank=True, db_default=[])
    error = models.TextField(blank=True, default="", db_default="")

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["connection", "-started_at"], name="servicenow_run_recent"),
        ]

    def __str__(self) -> str:
        return f"{self.connection_id} {self.started_at:%Y-%m-%d %H:%M} {self.state}"


# ─── Cisco Catalyst Center ───────────────────────────────────────────────────


class CatalystConnection(AddressPlacementMixin, TimestampedModel):
    """A Cisco Catalyst Center (DNA Center) Danbyte reads from. Never written to.

    ``address`` is a host or IP, with a port when it is not 443; the scheme is
    always https. ``credentials`` holds ``{"username", "password"}`` and is
    write-only through the API.
    """

    MODE_CHOICES = ServiceNowConnection.MODE_CHOICES
    TEST_CHOICES = ServiceNowConnection.TEST_CHOICES

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="catalyst_connections"
    )
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=260)
    credentials = EncryptedJSONField(default=dict, blank=True)
    verify_ssl = models.BooleanField(default=True)
    sync_mode = models.CharField(max_length=8, choices=MODE_CHOICES, default="review")
    enabled = models.BooleanField(default=True)

    last_test_at = models.DateTimeField(null=True, blank=True)
    last_test_status = models.CharField(
        max_length=8, choices=TEST_CHOICES, blank=True, default="")
    last_test_error = models.TextField(blank=True, default="")
    #: One entry per kind of data the last test tried (``catalyst_client.Check``).
    last_test_checks = models.JSONField(default=list, blank=True)
    #: The controller's release, as it last said it.
    version = models.CharField(max_length=64, blank=True, default="")

    # ── import (integrations.catalyst_sync) ──────────────────────────
    #: When the setup was finished; nothing is imported before that.
    setup_at = models.DateTimeField(null=True, blank=True)
    #: The kinds of device to read, ``[{"key", "role"}]`` (``catalyst_fields.GROUPS``);
    #: ``role`` is the id of the role new devices of that kind get, or None.
    groups = models.JSONField(default=list, blank=True)
    read_interfaces = models.BooleanField(default=True)
    read_modules = models.BooleanField(default=True, db_default=True)
    #: What a person last chose per device model on an accept:
    #: ``{device type id: {bay: module type id, or "" for empty}}``.
    module_choices = models.JSONField(default=dict, blank=True, db_default={})
    poll_interval_minutes = models.PositiveIntegerField(default=360)
    #: Days a device may be missing before that is raised for review.
    grace_days = models.PositiveSmallIntegerField(default=7)

    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_sync_status = models.CharField(
        max_length=8, choices=[("ok", "OK"), ("failed", "Failed")], blank=True, default="")
    last_sync_error = models.TextField(blank=True, default="")
    last_sync_counts = models.JSONField(default=dict, blank=True)
    #: Models no device type matches, and parts no module type matches:
    #: ``[{"kind": "device" or "module", "manufacturer", "model", "count"}]``.
    unmatched_models = models.JSONField(default=list, blank=True)
    #: End of the last run without an error. Null: the next one is a first
    #: run, and what it proposes waits for a person in every mode.
    last_full_at = models.DateTimeField(null=True, blank=True)
    #: Set while a run is queued or going, cleared when it ends.
    queued_at = models.DateTimeField(null=True, blank=True)
    #: Not before this: the controller's request limit was reached.
    retry_at = models.DateTimeField(null=True, blank=True)
    #: Where an unfinished run stands (``catalyst_sync.Progress``); the pages
    #: it read are :class:`CatalystPage` rows. Empty between runs.
    progress = models.JSONField(default=dict, blank=True)
    #: ``{"test", "preview", "run"}``: the calls made and the shape of the
    #: answers (``catalyst_diagnostics``). No value from the controller.
    diagnostics = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_catalyst_tenant_name")
        ]

    def __str__(self) -> str:
        return self.name


class CatalystSiteMap(TimestampedModel):
    """An area or building of the controller that is a site. Devices in it, or
    on a floor below it, are at that site. ``create`` without a ``site``: the
    new site waits in the review list. A building with no row is left out."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="catalyst_sites")
    connection = models.ForeignKey(
        CatalystConnection, on_delete=models.CASCADE, related_name="site_maps")
    ext_id = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    site = models.ForeignKey(
        "api.Site", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    create = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["connection", "ext_id"], name="uniq_catalyst_site")
        ]

    def __str__(self) -> str:
        return self.name


class CatalystFieldMap(TimestampedModel):
    """Who is right about one device field when both sides have a value. A
    field without a row follows ``catalyst_fields.FIELDS``."""

    KEEP = "danbyte"
    TAKE = "catalyst"
    ASK = "ask"
    RULE_CHOICES = [(KEEP, "Danbyte"), (TAKE, "Catalyst Center"), (ASK, "Ask")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="catalyst_fields")
    connection = models.ForeignKey(
        CatalystConnection, on_delete=models.CASCADE, related_name="field_maps")
    field = models.CharField(max_length=64)
    rule = models.CharField(max_length=10, choices=RULE_CHOICES, default=KEEP)

    class Meta:
        ordering = ["field"]
        constraints = [
            models.UniqueConstraint(fields=["connection", "field"], name="uniq_catalyst_field")
        ]

    def __str__(self) -> str:
        return f"{self.field}: {self.get_rule_display()}"


class CatalystLink(TimestampedModel):
    """Which device a controller record is. One per piece of hardware: each
    member of a stack has its own.

    ``key`` is the serial number when there is one, so a renamed or re-added
    device is still the same; ``ext_id`` is the controller's own id, which
    finds a device whose hardware was replaced. ``device`` is null once it was
    deleted in Danbyte: then it is proposed again, but never added by itself.
    """

    MATCH_CHOICES = [
        ("serial", "Serial number"),
        ("address", "Management address"),
        ("name", "Name and site"),
        ("manual", "Chosen"),
        ("created", "Created"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="catalyst_links")
    connection = models.ForeignKey(
        CatalystConnection, on_delete=models.CASCADE, related_name="links")
    key = models.CharField(max_length=300)
    ext_id = models.CharField(max_length=64, blank=True, default="")
    #: Its number in a stack; 0 for a device on its own.
    member = models.PositiveSmallIntegerField(default=0)
    name = models.CharField(max_length=255, blank=True, default="")
    device = models.ForeignKey(
        "api.Device", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="catalyst_links")
    matched_by = models.CharField(
        max_length=10, choices=MATCH_CHOICES, blank=True, default="")
    #: ``{field: the controller's value}`` where Danbyte's value was chosen:
    #: quiet until the controller says something else. ``bays_left`` holds the
    #: module bays a person left empty, with what was offered for them.
    kept = models.JSONField(default=dict, blank=True)
    #: Whether the controller reached it when it was last seen: ``yes``,
    #: ``no``, or "" when it did not say.
    reachable = models.CharField(max_length=3, blank=True, default="", db_default="")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    missing_since = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["connection", "key"], name="uniq_catalyst_link_key"),
            models.UniqueConstraint(
                fields=["connection", "device"], name="uniq_catalyst_link_device",
                condition=models.Q(device__isnull=False)),
        ]
        indexes = [models.Index(fields=["connection", "ext_id"], name="catalyst_link_ext")]

    def __str__(self) -> str:
        return self.name or self.key


class CatalystChange(TimestampedModel):
    """One proposal for one controller record, waiting for a person. Accepting
    it deletes it; a run drops it when it no longer holds."""

    SITE = "site"
    NEW = "new"
    LINK = "link"
    UPDATE = "update"
    AMBIGUOUS = "ambiguous"
    MISSING = "missing"
    KIND_CHOICES = ServiceNowChange.KIND_CHOICES

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="catalyst_changes")
    connection = models.ForeignKey(
        CatalystConnection, on_delete=models.CASCADE, related_name="changes")
    #: The link's key; ``site:<id>`` for a new site.
    key = models.CharField(max_length=300)
    ext_id = models.CharField(max_length=64, blank=True, default="")
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    device = models.ForeignKey(
        "api.Device", on_delete=models.CASCADE, null=True, blank=True,
        related_name="catalyst_changes")
    #: Where a new device would go. Also what scopes the row by site.
    site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    #: See ``catalyst_plan`` for what each kind holds.
    detail = models.JSONField(default=dict, blank=True)
    #: Digest of the controller's values the proposal rests on.
    fingerprint = models.CharField(max_length=64, blank=True, default="")
    #: A person has to choose something first; bulk accept skips it.
    needs_choice = models.BooleanField(default=False)
    #: Raised by a first run: Automatic leaves it for a person.
    held = models.BooleanField(default=False)
    ignored = models.BooleanField(default=False)
    #: Why the last attempt to accept it failed.
    error = models.TextField(blank=True, default="")
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["connection", "key"], name="uniq_catalyst_change_key")
        ]
        indexes = [
            models.Index(fields=["connection", "ignored", "kind", "name"],
                         name="catalyst_change_queue"),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.name}"


class CatalystPage(models.Model):
    """One page an unfinished run has read, cleaned: a run that stopped goes
    on after it. Deleted when the run ends."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(
        CatalystConnection, on_delete=models.CASCADE, related_name="pages")
    step = models.CharField(max_length=16)
    number = models.PositiveIntegerField()
    rows = models.JSONField(default=list)

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "step", "number"], name="uniq_catalyst_page")
        ]


class CatalystParts(models.Model):
    """The modules, power supplies and fans of one controller record, as last
    read. Kept between runs, because reading them takes a call per device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(
        CatalystConnection, on_delete=models.CASCADE, related_name="parts")
    ext_id = models.CharField(max_length=64)
    #: Digest of the serial numbers, models and line cards it had then.
    mark = models.CharField(max_length=64)
    read_at = models.DateTimeField()
    #: ``[{"p": part number, "s": serial, "n": name, "k": kind}]``.
    rows = models.JSONField(default=list)

    class Meta:
        ordering = ["ext_id"]
        constraints = [
            models.UniqueConstraint(fields=["connection", "ext_id"], name="uniq_catalyst_parts")
        ]


class CatalystRun(TimestampedModel):
    """One run of one connection, kept as a short record. A log, not an edit,
    so it stays out of the change log."""

    RUNNING = "running"
    OK = "ok"
    FAILED = "failed"
    STOPPED = "stopped"
    #: The request limit or the time ran out: the next run goes on from there.
    PAUSED = "paused"
    STATE_CHOICES = [
        (RUNNING, "Running"), (OK, "OK"), (FAILED, "Failed"), (STOPPED, "Stopped"),
        (PAUSED, "Paused"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="catalyst_runs")
    connection = models.ForeignKey(
        CatalystConnection, on_delete=models.CASCADE, related_name="runs")
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    state = models.CharField(max_length=8, choices=STATE_CHOICES, default=RUNNING)
    #: What it counted; ``applied`` holds what Automatic accepted.
    counts = models.JSONField(default=dict, blank=True)
    #: ``[{"name", "reason"}]``: records it skipped or could not match, capped.
    problems = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["connection", "-started_at"], name="catalyst_run_recent")]

    def __str__(self) -> str:
        return f"{self.connection_id} {self.started_at:%Y-%m-%d %H:%M} {self.state}"
