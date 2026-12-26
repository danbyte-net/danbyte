"""Long work that runs in the background: the record that says how far it is.

A :class:`BackgroundRun` is one piece of work a person started - an import, an
export - and everything needed to continue it after a worker died: who started
it, where it is, and what it did so far. ``jobs.runs`` works on them; what one
*kind* of run does lives with the feature it belongs to (``api/io_runs.py``).
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models

from core.models import TimestampedModel


class BackgroundRun(TimestampedModel):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    CANCELLED = "cancelled"
    FAILED = "failed"
    STATES = [
        (QUEUED, "Waiting"),
        (RUNNING, "Running"),
        (DONE, "Done"),
        (CANCELLED, "Cancelled"),
        (FAILED, "Stopped"),
    ]
    ACTIVE = (QUEUED, RUNNING)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    #: Whose work it is. None: the deployment's, such as deleting a tenant,
    #: which has to outlive the tenant.
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, null=True, blank=True,
        related_name="background_runs")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="background_runs")
    #: Kept so the list still names someone whose account is gone.
    user_name = models.CharField(max_length=255, blank=True, default="")
    #: The API token that started it. Not a foreign key: a deleted token must
    #: stop the run, not turn it into one with the user's own rights.
    token_id = models.UUIDField(null=True, blank=True)
    #: For the change log: "ui" or "api", and one id for all its entries.
    via = models.CharField(max_length=8, blank=True, default="")
    request_id = models.CharField(max_length=36, blank=True, default="")

    #: What it does: a key of ``jobs.runs.HANDLERS``.
    kind = models.CharField(max_length=32)
    #: The object type it works on, when there is one (``device``).
    object_type = models.CharField(max_length=64, blank=True, default="")
    #: What a list calls it: "Devices".
    title = models.CharField(max_length=200, blank=True, default="")
    #: What the kind needs to do the work, and what it wants to say after.
    params = models.JSONField(default=dict, blank=True)

    state = models.CharField(max_length=12, choices=STATES, default=QUEUED)
    #: Units of work (rows): all of them, and how many are finished. Written
    #: in the transaction that saves those rows, so it is always exact.
    total = models.PositiveIntegerField(null=True, blank=True)
    done = models.PositiveIntegerField(default=0)
    #: Outcomes by name: ``{"created": 4950, "failed": 50}``.
    counts = models.JSONField(default=dict, blank=True)
    #: Why it stopped, for the person who started it.
    detail = models.TextField(blank=True, default="")

    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    cancel_requested = models.BooleanField(default=False)

    #: The worker process holding it (null: none), when it last showed life,
    #: and how often it was picked up without getting any further.
    holder = models.UUIDField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    #: The queue job last asked to work on it.
    job_id = models.CharField(max_length=64, blank=True, default="")

    #: The file that came in and the one it made, by the name a person knows.
    #: Both live in ``jobs.run_files`` until ``files_until``.
    input_name = models.CharField(max_length=255, blank=True, default="")
    output_name = models.CharField(max_length=255, blank=True, default="")
    output_size = models.PositiveBigIntegerField(default=0)
    files_until = models.DateTimeField(null=True, blank=True)

    #: What the caller named the call that started it (``Idempotency-Key``),
    #: and a digest of what it asked for: the same call again gets this run.
    idempotency_key = models.CharField(max_length=200, blank=True, default="", db_default="")
    fingerprint = models.CharField(max_length=64, blank=True, default="", db_default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["tenant", "user", "-created_at"], name="bgrun_mine"),
            models.Index(fields=["state", "created_at"], name="bgrun_active",
                         condition=models.Q(state__in=["queued", "running"])),
        ]
        constraints = [
            # One of a kind at a time in a tenant, whatever the workers do.
            models.UniqueConstraint(
                fields=["tenant", "kind"], condition=models.Q(state="running"),
                name="uniq_bgrun_running_kind"),
            models.UniqueConstraint(
                fields=["tenant", "user", "idempotency_key"],
                condition=~models.Q(idempotency_key=""), name="uniq_bgrun_idempotency"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.title} ({self.state})"

    @property
    def active(self) -> bool:
        return self.state in self.ACTIVE


class RunIssue(models.Model):
    """One unit a run could not do: the row, and why. Saved in the same
    transaction as the rows around it, and removed with the run's files."""

    run = models.ForeignKey(BackgroundRun, on_delete=models.CASCADE, related_name="issues")
    #: Its place in the work, counted from 1.
    number = models.PositiveIntegerField()
    message = models.TextField()
    #: The unit as it came in, so it can be handed back to be corrected.
    data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(fields=["run", "number"], name="uniq_runissue_number"),
        ]

    def __str__(self) -> str:
        return f"{self.number}: {self.message[:80]}"


class RunOutbox(models.Model):
    """The webhook calls of one batch, saved with its rows and removed once
    they are queued. What is left belongs to a worker that died in between;
    the sweep queues it."""

    run = models.ForeignKey(BackgroundRun, on_delete=models.CASCADE, related_name="outbox")
    calls = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{len(self.calls)} calls of {self.run_id}"
