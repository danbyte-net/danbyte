"""Blueprints (#542, stage 1): a reusable set of objects, deployed at a site.

A :class:`Blueprint` is a tenant catalog entry - global, or local to one site
under enhanced site separation - whose YAML ``body`` declares typed
parameters and the objects to make (:mod:`blueprints.schema`). Deploying it
(:mod:`blueprints.engine`) makes every object through its own create API in one
transaction and leaves a :class:`BlueprintDeployment` with one
:class:`BlueprintDeploymentObject` per object made.

docs/features/blueprints.md
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from api.models import NumIdMixin
from core.models import Tenant, TimestampedModel


class Blueprint(NumIdMixin, TimestampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="blueprints")
    owning_site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    description = models.TextField(blank=True, default="", db_default="")
    #: The YAML document: ``parameters`` and ``objects``.
    body = models.TextField(blank=True, default="", db_default="")
    #: One more on every change of the body.
    version = models.PositiveIntegerField(default=1, db_default=1)
    #: Derived from the body on save: the normalised parameter list.
    parameters = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
    )
    #: Derived from the body on save: ``{kind: count}`` at default values.
    summary = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"], name="uniq_blueprint_tenant_slug"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def protected_label(self) -> str:
        return f"blueprint {self.name}"


class BlueprintDeployment(NumIdMixin, TimestampedModel):
    """One apply of a blueprint at a site. A record: it is never deleted.

    ``state`` says where it is: ``planned`` (staged as a planned change,
    nothing made yet - :mod:`blueprints.staging`), ``applied`` (the objects
    were made) or ``removed`` (what it made was deleted -
    :mod:`blueprints.teardown`)."""

    PLANNED = "planned"
    APPLIED = "applied"
    REMOVED = "removed"
    STATE_CHOICES = [(PLANNED, "Planned"), (APPLIED, "Applied"), (REMOVED, "Removed")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="blueprint_deployments"
    )
    blueprint = models.ForeignKey(
        Blueprint, on_delete=models.SET_NULL, null=True, blank=True, related_name="deployments",
    )
    #: The blueprint as it was applied: kept when the blueprint changes or goes.
    blueprint_name = models.CharField(max_length=128, blank=True, default="", db_default="")
    blueprint_version = models.PositiveIntegerField(default=1, db_default=1)
    body = models.TextField(blank=True, default="", db_default="")
    site = models.ForeignKey(
        "api.Site", on_delete=models.CASCADE, related_name="blueprint_deployments",
    )
    location = models.ForeignKey(
        "api.Location", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    #: The parameter values as given, by parameter name.
    values = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
    )
    #: ``{kind: count}`` of what was made.
    summary = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
    )
    #: The change-log cause every entry of the apply carries.
    cause = models.CharField(max_length=255, blank=True, default="", db_default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    state = models.CharField(
        max_length=8, choices=STATE_CHOICES, default=APPLIED, db_default=APPLIED,
    )
    #: Values typed in place of picks (``{where: value}``) and the steps
    #: whose clash was adopted (``[where]``), kept for a staged apply.
    overrides = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
    )
    adopt = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
    )
    #: The included blueprints as used (``blueprints``: slug, name, version
    #: and body each) and where their objects lie (``groups``), so Compare,
    #: a staged apply and an upgrade replay what was deployed
    #: (:mod:`blueprints.includes`). ``{}`` when it includes nothing.
    includes = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
    )
    #: When the run that made the objects began (staged: the apply, not the stage).
    started_at = models.DateTimeField(null=True, blank=True)
    #: When the objects were made; the baseline "changed since" is read against.
    applied_at = models.DateTimeField(null=True, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.blueprint_name} #{self.numid}" if self.numid else self.blueprint_name


class BlueprintDeploymentObject(models.Model):
    """One object of a deployment: one it made (``created``), one that was
    already there and it took over as it was (``adopted``), or an existing
    one it changed, such as a core switch whose port it cabled (``changed``)."""

    CREATED = "created"
    ADOPTED = "adopted"
    CHANGED = "changed"
    ROLE_CHOICES = [(CREATED, "Created"), (ADOPTED, "Adopted"), (CHANGED, "Changed")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    deployment = models.ForeignKey(
        BlueprintDeployment, on_delete=models.CASCADE, related_name="items",
    )
    kind = models.CharField(max_length=16)
    ref = models.CharField(max_length=128, blank=True, default="", db_default="")
    object_type = models.CharField(max_length=64)
    object_id = models.UUIDField()
    #: The object's name when it was made.
    name = models.CharField(max_length=255, blank=True, default="", db_default="")
    role = models.CharField(
        max_length=16, choices=ROLE_CHOICES, default=CREATED, db_default=CREATED,
    )
    position = models.PositiveIntegerField(default=0, db_default=0)
    #: When an upgrade last left it in step with the blueprint (made it, or
    #: found it unedited); "edited since" counts from here when later than
    #: the deployment's ``applied_at``. Null: from ``applied_at``.
    synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["position"]
        indexes = [
            models.Index(fields=["object_type", "object_id"], name="blueprintdeplobj_object"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.name}"


class BlueprintVersion(models.Model):
    """One saved body of a blueprint (docs/features/blueprints.md, Versions).

    Written whenever a save raises ``Blueprint.version``; never edited.
    Restoring one saves its body as a new version.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    blueprint = models.ForeignKey(
        Blueprint, on_delete=models.CASCADE, related_name="versions",
    )
    version = models.PositiveIntegerField()
    body = models.TextField(blank=True, default="", db_default="")
    note = models.CharField(max_length=200, blank=True, default="", db_default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["blueprint", "version"],
                                    name="uniq_blueprintversion_number"),
        ]

    def __str__(self) -> str:
        return f"{self.blueprint_id} v{self.version}"


class BlueprintDeploymentRevision(models.Model):
    """One upgrade of a deployment (docs/features/blueprints.md#upgrading-a-deployment).

    Written when an upgrade is applied; never edited. Keeps what the
    deployment was before: its version, body, values and includes, so the
    history of a deployment reads as a list of upgrades."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    deployment = models.ForeignKey(
        BlueprintDeployment, on_delete=models.CASCADE, related_name="revisions",
    )
    from_version = models.PositiveIntegerField()
    to_version = models.PositiveIntegerField()
    #: The deployment as it was before the upgrade.
    body = models.TextField(blank=True, default="", db_default="")
    values = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
    )
    includes = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
    )
    #: ``{made, changed, removed}``: how many objects the upgrade touched.
    changes = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
    )
    cause = models.CharField(max_length=255, blank=True, default="", db_default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.deployment_id} v{self.from_version} → v{self.to_version}"
