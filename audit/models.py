"""Change log - an append-only audit trail of object create/update/delete.

Records are written by ``audit.signals`` (model signals) with the acting user
captured by ``audit.middleware`` from the request. Each entry
carries a field-level diff so you can see exactly what changed.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models


class ChangeAction(models.TextChoices):
    CREATE = "create", "Created"
    UPDATE = "update", "Updated"
    DELETE = "delete", "Deleted"
    # A read that exposes secret material (e.g. a stored private key). Not a
    # mutation, but it must leave a trail - who pulled the secret, and when.
    REVEAL = "reveal", "Secret revealed"
    # An interactive session was opened to a device (the in-browser SSH
    # terminal). Not a data mutation, but a high-trust access event that must
    # leave a trail - who connected to which device, and when.
    CONNECT = "connect", "Connected"
    #: That session's end: how long it lasted and why it ended.
    DISCONNECT = "disconnect", "Disconnected"
    # A provision of an intended VM was sent to an automation runner. Danbyte
    # changes nothing itself; the trail says who asked for the build.
    PROVISION = "provision", "Provision requested"


class ChangeLogEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="changelog",
    )
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="changelog",
    )
    # Denormalised so the trail survives the user being deleted.
    user_name = models.CharField(max_length=255, blank=True, default="")

    action = models.CharField(max_length=16, choices=ChangeAction.choices)
    object_type = models.CharField(
        max_length=64, help_text="Model label, e.g. api.prefix."
    )
    object_label = models.CharField(
        max_length=64, help_text="Human model name, e.g. Prefix."
    )
    object_id = models.CharField(max_length=64)
    object_repr = models.CharField(max_length=255)
    # Site of the object at write time, captured here so row/site RBAC on the
    # change log survives the object being deleted (a DELETE entry outlives its
    # row, so we can't re-derive the site later). NULL = the object has no site
    # (global catalogs) or its site couldn't be resolved. Plain UUID (not an FK)
    # so deleting a Site never rewrites history.
    object_site_id = models.UUIDField(null=True, blank=True, db_index=True)

    # {field: {"old": ..., "new": ...}} for updates; "{}" for create/delete.
    changes = models.JSONField(default=dict, blank=True)
    # Full field snapshots: the whole row before the write
    # (update/delete) and after it (create/update). Null when not applicable -
    # a create has no pre state, a delete no post state.
    pre_change = models.JSONField(null=True, blank=True)
    post_change = models.JSONField(null=True, blank=True)
    # Groups every entry produced within a single request.
    request_id = models.CharField(max_length=36, blank=True, default="")
    # How the change arrived: session UI, API token, or a non-request write
    # (shell/worker). "" on rows from before the field existed.
    via = models.CharField(
        max_length=8,
        blank=True,
        default="",
        choices=[("ui", "UI"), ("api", "API"), ("chat", "Assistant"), ("system", "System")],
    )
    # Why a derived write happened, when the code making it says so: "Requirement
    # 'WMS to Broker': install added on wms-07". Blank for ordinary edits.
    cause = models.CharField(max_length=255, blank=True, default="", db_default="")

    # Who may do what (audit.access): accounts, groups, permissions, tokens,
    # sign-in and separation settings. Read by administrators only, kept for
    # its own time, and never edited or deleted one by one.
    access = models.BooleanField(default=False, db_default=False)
    # Of an access entry: the ids of the tenants it concerns ("*": all), and
    # the other objects it is about ("auth.group:3").
    about_tenants = ArrayField(models.CharField(max_length=36), null=True, blank=True)
    about = ArrayField(models.CharField(max_length=100), null=True, blank=True)

    # Only what the system wrote down for itself (audit.bookkeeping): a sync or
    # a poll, logged with Change log detail on Everything. Small, left out of
    # the change log unless asked for, and kept for a time of its own.
    routine = models.BooleanField(default=False, db_default=False)

    class Meta:
        ordering = ["-timestamp"]
        verbose_name_plural = "change log entries"
        indexes = [
            models.Index(fields=["timestamp"], name="idx_changelog_routine",
                         condition=models.Q(routine=True)),
            models.Index(fields=["-timestamp"], name="idx_changelog_access",
                         condition=models.Q(access=True)),
            GinIndex(fields=["about"], name="idx_changelog_about",
                     condition=models.Q(access=True)),
            models.Index(fields=["tenant", "-timestamp"]),
            models.Index(fields=["object_type", "object_id"]),
            models.Index(fields=["user", "-timestamp"]),
        ]

    def save(self, *args, **kwargs):
        from .access import TYPES

        if self.access and not self._state.adding:
            raise TypeError("An access entry is not edited.")
        if self.object_type in TYPES and not self.access:
            raise TypeError("audit.access writes the entries of accounts, groups, permissions "
                            "and tokens. A second one would say it twice.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.access:
            raise TypeError("An access entry is not deleted.")
        return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.action} {self.object_label} {self.object_repr}"


class JournalKind(models.TextChoices):
    INFO = "info", "Info"
    SUCCESS = "success", "Success"
    WARNING = "warning", "Warning"
    DANGER = "danger", "Danger"


class JournalEntry(models.Model):
    """A free-form, user-authored note attached to an object (a journal
    entry). Distinct from the auto change log: humans write these to record
    context, decisions, and operational notes. Object is referenced the same
    way as a change-log entry (``object_type`` label + ``object_id``)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="journal",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="journal_entries",
    )
    # Denormalised so the note survives the author being deleted.
    author_name = models.CharField(max_length=255, blank=True, default="")

    object_type = models.CharField(
        max_length=64, help_text="Model label, e.g. api.prefix."
    )
    object_id = models.CharField(max_length=64)
    # Site of the target object at write time - row/site RBAC on notes without
    # re-fetching the (possibly deleted) object. NULL = no site / unresolved.
    object_site_id = models.UUIDField(null=True, blank=True, db_index=True)

    kind = models.CharField(
        max_length=8, choices=JournalKind.choices, default=JournalKind.INFO
    )
    comments = models.TextField()

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "journal entries"
        indexes = [
            models.Index(fields=["object_type", "object_id", "-created_at"]),
            models.Index(fields=["tenant", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"Journal {self.kind} on {self.object_type} {self.object_id}"
