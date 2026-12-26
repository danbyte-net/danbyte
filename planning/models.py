"""Planning - kanban boards, tasks, and generic links into the inventory.

The board model follows the "status as a row, not an enum" design: each board
owns editable :class:`TaskStatus` rows whose ``semantic_group`` (backlog /
unstarted / started / completed / cancelled) carries the meaning code keys off,
while the row itself (name, colour, order) stays user-editable. Creating a
board seeds four deterministic, fully-editable statuses - required bootstrap,
never demo data.

Tasks attach any Danbyte object through :class:`TaskLink`, which copies the
``Document`` generic-reference pattern (``object_type`` label + ``object_id`` +
denormalised ``object_site_id``) so RBAC and site separation apply the same way
everywhere. Comments reuse ``audit.JournalEntry`` - a task is just another
registered object type.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models

from core.models import TaggableMixin, Tenant, TimestampedModel
from core.told import LABELS, forget_address


class Board(TaggableMixin, TimestampedModel):
    """A named kanban surface - e.g. "DC migration" or "Daily ops"."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="planning_boards"
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    description = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_board_slug_per_tenant"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SemanticGroup(models.TextChoices):
    BACKLOG = "backlog", "Backlog"
    UNSTARTED = "unstarted", "Unstarted"
    STARTED = "started", "Started"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"


# The deterministic bootstrap statuses every new board starts with. Editable
# and deletable afterwards - the seed exists so a fresh board is usable, not to
# impose a workflow.
DEFAULT_STATUSES = [
    ("Backlog", SemanticGroup.BACKLOG, "#a1a1aa", 100),
    ("To do", SemanticGroup.UNSTARTED, "#3b82f6", 200),
    ("In progress", SemanticGroup.STARTED, "#f59e0b", 300),
    ("Done", SemanticGroup.COMPLETED, "#10b981", 400),
]


class TaskStatus(TimestampedModel):
    """A board column. ``semantic_group`` carries the immutable meaning (is it
    "done"?); everything visible is user-editable."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="planning_statuses"
    )
    board = models.ForeignKey(
        Board, on_delete=models.CASCADE, related_name="statuses"
    )
    name = models.CharField(max_length=64)
    semantic_group = models.CharField(
        max_length=12, choices=SemanticGroup.choices,
        default=SemanticGroup.UNSTARTED,
    )
    color = models.CharField(max_length=7, blank=True, default="")
    weight = models.PositiveIntegerField(
        default=100, help_text="Lower weights order columns left to right."
    )
    is_default = models.BooleanField(
        default=False,
        help_text="Copy this column onto newly created boards (instead of the "
        "built-in four). Deduplicated by name across boards.",
    )

    class Meta:
        ordering = ["weight", "name"]
        verbose_name_plural = "task statuses"
        constraints = [
            models.UniqueConstraint(
                fields=["board", "name"], name="uniq_status_name_per_board"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.board_id})"


class TaskLabel(TimestampedModel):
    """A tenant-wide coloured label, shared across boards."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="planning_labels"
    )
    name = models.CharField(max_length=64)
    color = models.CharField(max_length=7, blank=True, default="")
    weight = models.PositiveIntegerField(default=100)

    class Meta:
        ordering = ["weight", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_label_name_per_tenant"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Milestone(TimestampedModel):
    """A named target on a board - "Rack A cutover", "Q3 audit" - that tasks
    roll up to. Optional due date; surfaces on cards and (phase 2) on the
    planning calendar."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="planning_milestones"
    )
    board = models.ForeignKey(
        Board, on_delete=models.CASCADE, related_name="milestones"
    )
    name = models.CharField(max_length=120)
    due_date = models.DateField(null=True, blank=True)
    color = models.CharField(max_length=7, blank=True, default="")
    weight = models.PositiveIntegerField(default=100)

    class Meta:
        ordering = ["weight", "due_date", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["board", "name"], name="uniq_milestone_name_per_board"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class TaskPriority(models.TextChoices):
    NONE = "none", "None"
    LOW = "low", "Low"
    MEDIUM = "medium", "Medium"
    HIGH = "high", "High"
    URGENT = "urgent", "Urgent"


class Task(TimestampedModel):
    """A card on a board. Dates are optional - a dated task also appears on the
    planning calendar (phase 2)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="planning_tasks"
    )
    board = models.ForeignKey(Board, on_delete=models.CASCADE, related_name="tasks")
    status = models.ForeignKey(
        TaskStatus, on_delete=models.PROTECT, related_name="tasks"
    )
    title = models.CharField(max_length=255)
    description = models.TextField(
        blank=True, default="",
        help_text="Markdown subset (headings, lists, code, links).",
    )
    priority = models.CharField(
        max_length=8, choices=TaskPriority.choices, default=TaskPriority.NONE
    )
    assignees = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="planning_tasks"
    )
    #: The owning team queue (ITSM "assignment group"): the box the work sits
    #: in, while ``assignees`` are the individuals actually doing it. Members
    #: get a heads-up when a task lands in their queue.
    assigned_group = models.ForeignKey(
        "auth.Group", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="planning_tasks",
    )
    labels = models.ManyToManyField(TaskLabel, blank=True, related_name="tasks")
    milestone = models.ForeignKey(
        Milestone, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="tasks",
    )
    start_date = models.DateField(null=True, blank=True)
    #: Optional refinements: a task stays date-scheduled (reminders, digest,
    #: month view all reason in days); a time only sharpens where the hour
    #: grid draws it. Meaningless without the matching date.
    start_time = models.TimeField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    due_time = models.TimeField(null=True, blank=True)
    weight = models.PositiveIntegerField(
        default=100, help_text="Ordering within the status column."
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="created_planning_tasks",
    )

    class Meta:
        ordering = ["weight", "created_at"]
        indexes = [
            models.Index(fields=["board", "status", "weight"]),
            models.Index(fields=["tenant", "due_date"]),
        ]

    def __str__(self) -> str:
        return self.title


class TaskLink(TimestampedModel):
    """A generic reference from a task to any registered Danbyte object -
    the Document pattern: label + id + denormalised site for separation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="planning_task_links"
    )
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="links")
    object_type = models.CharField(
        max_length=64, help_text="Model label, e.g. api.device."
    )
    object_id = models.UUIDField()
    object_site_id = models.UUIDField(null=True, blank=True, db_index=True)
    note = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["task", "object_type", "object_id"],
                name="uniq_link_per_task_object",
            ),
        ]
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def __str__(self) -> str:
        return f"{self.task_id} → {self.object_type}:{self.object_id}"


def task_due_key(task) -> str:
    """The task's due moment as a stable string - ``2026-10-12`` or
    ``2026-10-12T14:30:00``. An overdue dismissal stores this, so moving the
    due date (or time) re-arms the warning."""
    if task.due_date is None:
        return ""
    if task.due_time is None:
        return task.due_date.isoformat()
    return f"{task.due_date.isoformat()}T{task.due_time.isoformat()}"


class TaskOverdueDismissal(models.Model):
    """One user hid the overdue warning for one task at one due moment.

    Personal UI state, not inventory: not audited. Tenant comes from the task,
    and the row goes with the task or the user. ``due_key`` is server-computed
    (:func:`task_due_key`); a dismissal whose key no longer matches the task's
    due moment is ignored, so a rescheduled task warns again."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    task = models.ForeignKey(
        Task, on_delete=models.CASCADE, related_name="overdue_dismissals"
    )
    due_key = models.CharField(max_length=32)
    dismissed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "task"], name="uniq_overdue_dismissal_per_user_task"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} hid {self.task_id} @ {self.due_key}"


class PlannedChangeState(models.TextChoices):
    PLANNED = "planned", "Planned"
    APPLIED = "applied", "Applied"
    CANCELLED = "cancelled", "Cancelled"


class PlannedChangeKind(models.TextChoices):
    UPDATE = "update", "Edit an object"
    CREATE = "create", "Create an object"
    #: A staged upgrade of a blueprint deployment (blueprints.upgrade).
    UPGRADE = "upgrade", "Upgrade a deployment"
    #: Only in a change set: a task never plans a delete.
    DELETE = "delete", "Delete an object"
    #: Only in the undo of a change set: a deleted object, back with its id.
    RESTORE = "restore", "Bring an object back"

    @classmethod
    def born(cls) -> tuple[str, ...]:
        """The kinds whose object is not live before the change runs."""
        return (cls.CREATE, cls.RESTORE)


class ChangeSetState(models.TextChoices):
    """Where a change set is. Submitted and approved are for the second person a
    tenant may ask for (:mod:`planning.approval`); any change to the set takes
    it back to open."""

    OPEN = "open", "Open"
    SUBMITTED = "submitted", "Waiting for approval"
    APPROVED = "approved", "Approved"
    MERGED = "merged", "Merged"
    CLOSED = "closed", "Closed"

    @classmethod
    def live(cls) -> tuple[str, ...]:
        """The states of a set still being worked on: it takes changes."""
        return (cls.OPEN, cls.SUBMITTED, cls.APPROVED)


class ChangeSetRisk(models.TextChoices):
    LOW = "low", "Low"
    MEDIUM = "medium", "Medium"
    HIGH = "high", "High"


class ApprovalKind(models.TextChoices):
    """The two kinds of approval, which say nothing about each other. Technical:
    somebody who could make every change themselves looked at it. Business:
    somebody who need not edit anything decides whether and when it goes live."""

    TECHNICAL = "technical", "Technical"
    BUSINESS = "business", "Business"


class ApprovalRule(TimestampedModel):
    """When a tenant's change sets need approval, and by how many people
    (:mod:`planning.approval_rules`). Every rule that applies to a set counts,
    so their order says nothing."""

    class When(models.TextChoices):
        ALWAYS = "always", "Always"
        SITES = "sites", "Something changes at"
        TYPES = "types", "It changes"
        TAGS = "tags", "It touches something tagged"
        ROLES = "roles", "It touches a device with role"
        RISK = "risk", "The risk is at least"
        DELETES = "deletes", "It deletes something"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="approval_rules")
    when = models.CharField(max_length=8, choices=When.choices, default=When.ALWAYS)
    # The ids, type labels or risk ``when`` is about, and the names they had:
    # a rule whose site, tag or role is deleted counts for every set and says so.
    match = models.JSONField(default=list, blank=True)
    names = models.JSONField(default=dict, blank=True)
    # How many people of each kind, 0 for none of that kind.
    technical = models.PositiveSmallIntegerField(default=0)
    business = models.PositiveSmallIntegerField(default=0)
    # Only members of this group count. No foreign key: with the group deleted
    # nobody meets the rule, instead of everybody.
    technical_group = models.IntegerField(null=True, blank=True)
    business_group = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        from .approval_rules import sentence

        return sentence(self)[:200]


class ChangeSet(TimestampedModel):
    """Changes prepared together and put live in one transaction (#582).

    A container of :class:`PlannedChange` rows, in order: the same diff, the
    same check that the live value did not move and the same write as a change
    planned on a task. What it adds is that new objects get their id when they
    are added, so a rack can point at a site that does not exist yet, and that
    a merge is all or nothing (:mod:`planning.change_sets`).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="change_sets"
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    state = models.CharField(
        max_length=12, choices=ChangeSetState.choices, default=ChangeSetState.OPEN
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    # Counts up with every change added, edited or taken out: a review is of
    # one revision, and a merge names the revision that was reviewed.
    revision = models.PositiveIntegerField(default=0)
    review = models.JSONField(
        null=True, blank=True,
        help_text="The last review: per change what it did or why it failed.",
    )
    review_revision = models.PositiveIntegerField(null=True, blank=True)
    # The revision the kept rows (AfterRow) are of: what the pages show to
    # whoever looks at the set.
    after_revision = models.PositiveIntegerField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    merged_at = models.DateTimeField(null=True, blank=True)
    merged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    # Why it went live without the second person the tenant asks for.
    merge_reason = models.CharField(
        max_length=500, blank=True, default="", db_default="")
    closed_at = models.DateTimeField(null=True, blank=True)

    # Everybody who added, edited or took out a change: none of them may
    # approve. Kept when their change is gone again.
    editors = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+", blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    # The outcome that was approved (the review's token): a merge that comes
    # out any other way needs approval again.
    approved_token = models.CharField(
        max_length=40, blank=True, default="", db_default="")
    # An undo of a merged set, or merging it again after that, is a round of
    # that set, its origin (planning.undo). ``undoes`` is the merge it takes
    # back: the origin's own, or that of the round before. ``redo``: it puts
    # the set live again. A person sees the origin and its one state.
    undoes = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="undos")
    origin = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True, related_name="rounds")
    redo = models.BooleanField(default=False, db_default=False)
    # Of a merged set: when it was last undone, while it is.
    undone_at = models.DateTimeField(null=True, blank=True)
    undone_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    # What the people who approve decide on besides the changes. The reason is
    # the description. No risk chosen counts as high where a rule asks for it.
    risk = models.CharField(max_length=6, choices=ChangeSetRisk.choices, blank=True,
                            default="", db_default="")
    planned_from = models.DateTimeField(null=True, blank=True)
    planned_to = models.DateTimeField(null=True, blank=True)
    impact = models.TextField(blank=True, default="", db_default="")
    rollback = models.TextField(blank=True, default="", db_default="")
    change_number = models.CharField(max_length=64, blank=True, default="", db_default="")
    change_url = models.URLField(max_length=500, blank=True, default="", db_default="")
    # Told when it is approved besides the people at its sites
    # (planning.affected), and what they were told last.
    tell_users = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+", blank=True)
    tell_groups = models.ManyToManyField("auth.Group", related_name="+", blank=True)
    announced = models.JSONField(null=True, blank=True)
    # The approvals that were asked for when it was submitted and when it was
    # merged, with the rules that asked: kept with the set, whatever becomes
    # of the rules.
    asked = models.JSONField(null=True, blank=True)

    # When its people were last told that nothing happens to it.
    reminded_at = models.DateTimeField(null=True, blank=True)
    # What started it, when that was not a person at a page: "token", "script"
    # or "assistant", its name as it was, and the key planning.proposing finds
    # the set by when the same proposer writes again.
    proposer_kind = models.CharField(max_length=12, blank=True, default="", db_default="")
    proposer_name = models.CharField(max_length=150, blank=True, default="", db_default="")
    proposer_key = models.CharField(max_length=80, blank=True, default="", db_default="")

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["proposer_key"], name="idx_changeset_proposer",
                         condition=~models.Q(proposer_key="")),
            models.Index(fields=["tenant", "state"], name="idx_changeset_tenant_state"),
        ]

    def __str__(self) -> str:
        return self.name

    def changes(self):
        """Its changes, in the order they were added."""
        return PlannedChange.in_sets.filter(change_set=self).order_by("position", "created_at")


class MergeCopy(models.Model):
    """What was there before a change set was merged, kept with the merge so it
    can be undone (planning.undo). Written in the merge's transaction, never
    shown, and forgotten after ``until``."""

    change_set = models.OneToOneField(
        ChangeSet, on_delete=models.CASCADE, primary_key=True, related_name="copy")
    data = models.JSONField(null=True)
    # Why there is no usable copy, in a line for the set's page.
    why_not = models.CharField(max_length=200, blank=True, default="")
    until = models.DateTimeField(db_index=True)
    dropped = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"copy of {self.change_set_id}"


class ChangeSetApproval(models.Model):
    """One person's approval of a change set as it is now. Withdrawing it
    deletes the row; that it was there stays in :class:`ChangeSetEvent`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    change_set = models.ForeignKey(
        ChangeSet, on_delete=models.CASCADE, related_name="approvals")
    kind = models.CharField(max_length=9, choices=ApprovalKind.choices)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    # The name as it was, for when the account is gone.
    user_name = models.CharField(max_length=255, blank=True, default="")
    comment = models.TextField(blank=True, default="")
    # The outcome they approved (the review's token).
    token = models.CharField(max_length=40, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["change_set", "kind", "user"],
                                    name="uniq_change_set_approval"),
        ]

    def __str__(self) -> str:
        return f"{self.change_set_id}: {self.kind} by {self.user_name}"


class AfterRow(models.Model):
    """One row as a change set leaves it (planning.looking), to show the pages
    with it. No credentials in it. Never shown itself: the page that reads it
    applies its reader's rights, as to any row."""

    class Kind(models.TextChoices):
        NEW = "new", "New"
        CHANGED = "changed", "Changed"
        GONE = "gone", "Deleted"

    id = models.BigAutoField(primary_key=True)
    change_set = models.ForeignKey(
        ChangeSet, on_delete=models.CASCADE, related_name="after_rows")
    table = models.CharField(max_length=80)
    #: The row's primary key as text.
    key = models.CharField(max_length=64)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    #: A new row whole, of a changed one only what changed.
    row = models.JSONField(null=True)

    class Meta:
        indexes = [models.Index(
            fields=["change_set", "table", "kind"], name="idx_afterrow_set_table")]

    def __str__(self) -> str:
        return f"{self.table} {self.key}: {self.kind}"


class ChangeSetEvent(models.Model):
    """What happened to a change set on its way: submitted, approved, sent back
    with a comment. Written with the state it leads to and never edited. Being
    told is one row per recipient (:mod:`planning.activity`)."""

    class Kind(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        APPROVED = "approved", "Approved"
        APPROVED_BUSINESS = "approved_business", "Approved for the business"
        SENT_BACK = "sent_back", "Sent back"
        WITHDRAWN = "withdrawn", "Approval withdrawn"
        MERGED = "merged", "Merged"
        MERGED_UNAPPROVED = "merged_unapproved", "Merged without approval"
        PAST_RULE = "past_rule", "Past a blocking rule"
        OUTSIDE = "outside_window", "Outside the planned time"
        CLOSED = "closed", "Closed"
        REOPENED = "reopened", "Reopened"
        # Not written: read off the set's rounds (planning.undo.rounds_of).
        UNDONE = "undone", "Undone"
        # Beside its way: what the activity lists besides the steps.
        REVIEWED = "reviewed", "Reviewed"
        CHANGED = "changed", "Changed"
        TOLD = "told", "Told"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    change_set = models.ForeignKey(ChangeSet, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    # The name as it was, for when the account is gone.
    user_name = models.CharField(max_length=255, blank=True, default="")
    comment = models.TextField(blank=True, default="")
    # By kind: ``problems`` of a review, ``changes`` of an edit, ``own`` when
    # somebody took their own approval back; for being told ``about`` and, for
    # a comment, its ``comment``.
    data = models.JSONField(default=dict, blank=True, db_default=models.Value(
        {}, models.JSONField()))
    # Being told: who, and how.
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=forget_address, null=True, blank=True,
        related_name="+")
    recipient_name = models.CharField(max_length=255, blank=True, default="", db_default="")
    address = models.CharField(max_length=254, blank=True, default="", db_default="")
    bell = models.BooleanField(default=False, db_default=False)
    mail = models.CharField(max_length=10, choices=list(LABELS.items()), blank=True,
                            default="", db_default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.change_set_id}: {self.kind}"


class ChangeSetComment(models.Model):
    """What somebody who can see a change set said about it, or about one
    change in it. It touches neither the set nor its approvals, and does not
    make its writer somebody who worked on it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    change_set = models.ForeignKey(
        ChangeSet, on_delete=models.CASCADE, related_name="comments")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    # The name as it was, for when the account is gone.
    user_name = models.CharField(max_length=255, blank=True, default="")
    text = models.TextField()
    # The change it is about, if one: who may not view that doesn't get the
    # comment either. What it was, for when it is taken out of the set.
    change = models.ForeignKey(
        "PlannedChange", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    change_name = models.CharField(max_length=255, blank=True, default="")
    object_type = models.CharField(max_length=80, blank=True, default="")
    object_site_id = models.UUIDField(null=True, blank=True)
    mentioned = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.change_set_id}: {self.user_name}"


class _OnTasks(models.Manager):
    """Changes planned on a task or on their own. Those in a change set have
    their own pages and rules, so every planning screen reads through this."""

    def get_queryset(self):
        return super().get_queryset().filter(change_set__isnull=True)


class _InSets(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(change_set__isnull=False)


class PlannedChange(TimestampedModel):
    """A change planned on the inventory - one saved edit, in a task or not.

    Planning *is* editing: the operator opens the object's own edit form, changes
    whatever they want, and saves. Nothing is written; the fields that actually
    differ land here as a change set. "Create" works the same way through the
    object's create form. When the work is done an operator **applies** it and
    Danbyte writes the values through the target's normal serializer.

    Applying updates *Danbyte's* record - pushing configuration to hardware is
    the separate automation/deploy path. Nothing applies itself: a plan is
    documentation until a human confirms the work happened, so there is no
    scheduler here.

    ``payload`` is write-shaped (the same keys the API accepts) and, for an
    update, holds **only the keys that differ** - the server diffs the submitted
    form against the live object so no diff logic is duplicated per form.
    ``before`` snapshots just those keys, which drives both the displayed diff
    and the staleness check at apply time. ``display`` is rendered at plan time
    so the task still reads "Status: Active → Decommissioning" after the
    referenced Status row is renamed or deleted - the same denormalisation
    rationale as ``object_site_id``.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="planning_planned_changes"
    )
    # Optional: a change stands on its own, with its own title, date and
    # responsible person. Deleting a task asks whether its open changes stay
    # (they lose the task) or go with it (TaskViewSet.destroy).
    task = models.ForeignKey(
        Task, on_delete=models.CASCADE, related_name="planned_changes",
        null=True, blank=True,
    )
    title = models.CharField(max_length=120, blank=True, default="", db_default="")
    # In a change set instead of a task, at this place in its order. There
    # ``object_id`` of a create is set when it is added, and the title is the
    # object's name.
    change_set = models.ForeignKey(
        ChangeSet, on_delete=models.CASCADE, related_name="+", null=True, blank=True,
    )
    position = models.PositiveIntegerField(null=True, blank=True)
    # What a create in a change set brings: ``rows``, the parts that come with
    # it (a device's ports) with the ids they will have, and ``row`` and
    # ``picker``, what its list and a picker show for it.
    made = models.JSONField(null=True, blank=True)
    responsible = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="planned_changes",
    )
    # When the responsible person was told the change is late; told once.
    late_told_on = models.DateField(null=True, blank=True)

    kind = models.CharField(
        max_length=7, choices=PlannedChangeKind.choices,
        default=PlannedChangeKind.UPDATE,
    )
    # Generic reference - the Document/TaskLink triple. For a create this names
    # the model to create and object_id is empty until it is applied.
    object_type = models.CharField(
        max_length=64, help_text="Model label, e.g. api.interface."
    )
    object_id = models.UUIDField(null=True, blank=True)
    object_site_id = models.UUIDField(null=True, blank=True, db_index=True)
    # A link between two sites (planning.site_links): a cable whose ends
    # are at two sites, proposed by the near site (object_site_id) and
    # waiting for the far site here to accept it. Null on every other change.
    far_site_id = models.UUIDField(null=True, blank=True, db_index=True)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    reject_reason = models.CharField(
        max_length=255, blank=True, default="", db_default=""
    )

    payload = models.JSONField(
        default=dict,
        help_text="Write-shaped fields. For an edit, only what differs.",
    )
    before = models.JSONField(
        default=dict, blank=True,
        help_text="The live values of payload's keys when this was planned.",
    )
    display = models.JSONField(
        default=list, blank=True,
        help_text="[{field, label, from, to}] rendered at plan time.",
    )
    # Stamped when a create is applied, so the plan points at what it made.
    created_object_id = models.UUIDField(null=True, blank=True)

    # Optional per-change implementation date. One task often changes several
    # things on different days ("Friday disable the port, Monday decommission
    # the device"), and the target's badge needs *that* object's date. Null
    # falls back to the task's due date - see `effective_date`.
    planned_for = models.DateField(null=True, blank=True)

    state = models.CharField(
        max_length=9, choices=PlannedChangeState.choices,
        default=PlannedChangeState.PLANNED,
    )
    note = models.CharField(max_length=255, blank=True, default="")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    applied_at = models.DateTimeField(null=True, blank=True)
    applied_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )

    objects = _OnTasks()
    in_sets = _InSets()

    class Meta:
        ordering = ["planned_for", "created_at"]
        # No uniqueness: a task may legitimately stage several edits to one
        # object (and two tasks may propose the same change - the badge's count
        # says more about that than a 400 would).
        indexes = [
            # The badge's reverse lookup only ever asks about open plans.
            models.Index(
                fields=["object_type", "object_id"],
                condition=models.Q(state="planned"),
                name="idx_pchange_open_target",
            ),
            models.Index(fields=["object_type", "object_id"],
                         name="idx_pchange_target"),
            models.Index(fields=["tenant", "state"],
                         name="idx_pchange_tenant_state"),
            models.Index(fields=["task", "state"], name="idx_pchange_task_state"),
            models.Index(fields=["responsible", "state"],
                         name="idx_pchange_resp_state"),
            models.Index(fields=["change_set", "position"],
                         condition=models.Q(change_set__isnull=False),
                         name="idx_pchange_set"),
        ]

    def __str__(self) -> str:
        what = ", ".join(str(d.get("label") or d.get("field")) for d in self.display)
        if self.kind == PlannedChangeKind.CREATE:
            return f"new {self.object_type}: {what}"
        return f"{self.object_type}:{self.object_id} {what}"

    @property
    def effective_date(self):
        """When this change is expected to land: its own date, else the task's
        due date. What the target's badge counts down to."""
        if self.planned_for or self.task_id is None:
            return self.planned_for
        return self.task.due_date

    @property
    def label(self) -> str:
        """Its title, else what it changes."""
        if self.title:
            return self.title
        what = ", ".join(str(d.get("label") or d.get("field")) for d in self.display or [])
        return what or self.object_type.split(".")[-1]


def seed_default_statuses(board: Board) -> None:
    """Create the four bootstrap statuses for a new board. Deterministic and
    idempotent - safe to call twice; existing names are left alone."""
    for name, group, color, weight in DEFAULT_STATUSES:
        TaskStatus.objects.get_or_create(
            board=board, name=name,
            defaults={
                "tenant": board.tenant, "semantic_group": group,
                "color": color, "weight": weight,
            },
        )
