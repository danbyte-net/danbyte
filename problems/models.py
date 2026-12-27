"""Problems people report: who is responsible for what, what was reported, and
what became of it.

A :class:`Problem` is what a team works on. Each person who reported it has a
:class:`ProblemReport` of their own, with their own number, so somebody who may
not know of the others only ever sees theirs (:mod:`problems.known`).

docs/architecture/problems.md
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models.deletion import SET_NULL, ProtectedError
from django.utils import timezone

from core.models import SettingsRow, Tenant, TimestampedModel

from .kinds import CHOICES as KIND_CHOICES

ME, SEVERAL, EVERYBODY = "me", "several", "everybody"
AFFECTED = [(ME, "Only me"), (SEVERAL, "Several people"), (EVERYBODY, "Everybody")]
#: From quiet to loud.
RANK = {ME: 0, SEVERAL: 1, EVERYBODY: 2}

ALL, SOME = "all", "some"

WORK_HOURS = {str(d): [["08:00", "16:00"]] for d in range(5)}


def work_hours() -> dict:
    return {day: [list(s) for s in spans] for day, spans in WORK_HOURS.items()}


def protect_while_open(collector, field, sub_objs, using) -> None:
    """``on_delete`` for the team of a problem: somebody has to work on it."""
    held = list(sub_objs.using(using).filter(status__in=Problem.OPEN))
    if held:
        raise ProtectedError("The team has open problems.", set(held))
    SET_NULL(collector, field, sub_objs, using)


def forget_person(collector, field, sub_objs, using) -> None:
    """``on_delete`` for the account of a reporter: what they reported stays,
    their name and address go."""
    collector.add_field_update(field, None, sub_objs)
    for name in ("reporter_name", "reporter_email"):
        collector.add_field_update(field.model._meta.get_field(name), "", sub_objs)


class ProblemRule(TimestampedModel):
    """Who is responsible for which objects (:mod:`problems.rules`)."""

    LOUD, ALWAYS, NEVER = "everybody", "always", "never"
    NIGHT = [(LOUD, "Only when everybody is affected"), (ALWAYS, "Every report"),
             (NEVER, "No report")]
    VISIBLE = [("", "As the tenant"), (ALL, "Everybody who can see the object"),
               (SOME, "Only the team and chosen groups")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="problem_rules")
    owning_site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="Set = the rule of that site, for its own objects only; "
        "empty = the whole tenant.",
    )
    name = models.CharField(max_length=128)
    enabled = models.BooleanField(default=True)
    position = models.PositiveIntegerField(default=0)
    team = models.ForeignKey(
        "oncall.OnCallTeam", on_delete=models.PROTECT, related_name="problem_rules")
    object_types = ArrayField(
        models.CharField(max_length=32, choices=KIND_CHOICES), default=list, blank=True)
    # Of one field any value counts; all fields that are set must match.
    sites = models.ManyToManyField("api.Site", blank=True, related_name="+")
    roles = models.ManyToManyField("api.DeviceRole", blank=True, related_name="+")
    device_types = models.ManyToManyField("api.DeviceType", blank=True, related_name="+")
    manufacturers = models.ManyToManyField("api.Manufacturer", blank=True, related_name="+")
    tags = models.ManyToManyField("core.Tag", blank=True, related_name="+")
    #: Which of the fields above are set. When the last site of a rule is
    #: deleted, the rule matches nothing instead of everything.
    limits = ArrayField(models.CharField(max_length=16), default=list, blank=True, editable=False)
    text = models.TextField(
        max_length=1000, blank=True, default="", help_text="Shown above the form.")
    night = models.CharField(
        max_length=10, choices=NIGHT, default=LOUD,
        help_text="Which reports are asked at once outside the hours.")
    hours = models.JSONField(
        default=work_hours, blank=True,
        help_text="Weekly hours on the clock of the team, keyed 0 (Mon) to 6 (Sun). "
        "Empty = always.")
    visible = models.CharField(max_length=4, choices=VISIBLE, blank=True, default="")
    visible_groups = models.ManyToManyField("auth.Group", blank=True, related_name="+")

    class Meta:
        verbose_name = "problem rule"
        ordering = ["position", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_problemrule_tenant_name"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def protected_label(self) -> str:
        return f"problem rule {self.name}"


class ProblemRulePick(models.Model):
    """One object picked by hand, or taken out of a rule."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rule = models.ForeignKey(ProblemRule, on_delete=models.CASCADE, related_name="picks")
    object_type = models.CharField(max_length=32, choices=KIND_CHOICES)
    object_id = models.UUIDField()
    exclude = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["rule", "object_type", "object_id"], name="uniq_problemrulepick"),
        ]

    def __str__(self) -> str:
        return f"{'Not ' if self.exclude else ''}{self.object_type} {self.object_id}"


class Problem(models.Model):
    """What a team works on."""

    NEW, TAKEN, SOLVED = "new", "taken", "solved"
    NOT_A_PROBLEM, DUPLICATE = "not_a_problem", "duplicate"
    STATUSES = [(NEW, "New"), (TAKEN, "Taken"), (SOLVED, "Solved"),
                (NOT_A_PROBLEM, "Not a problem"), (DUPLICATE, "Duplicate")]
    OPEN = (NEW, TAKEN)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="problems")
    #: That of the first report. Reports and problems count together.
    number = models.PositiveIntegerField(editable=False)
    object_type = models.CharField(max_length=32, choices=KIND_CHOICES)
    object_id = models.UUIDField()
    #: The name when it was reported; it outlives the object.
    object_name = models.CharField(max_length=255, blank=True, default="")
    #: The site of the object when it was reported.
    site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    rule = models.ForeignKey(
        ProblemRule, on_delete=models.SET_NULL, null=True, blank=True, related_name="problems")
    team = models.ForeignKey(
        "oncall.OnCallTeam", on_delete=protect_while_open, null=True, blank=True,
        related_name="problems")
    team_name = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(max_length=16, choices=STATUSES, default=NEW)
    affected = models.CharField(max_length=10, choices=AFFECTED, default=ME)
    created_at = models.DateTimeField(default=timezone.now)
    #: When somebody is asked: at once, or when the hours begin.
    looked_at = models.DateTimeField(null=True, blank=True)
    taken_at = models.DateTimeField(null=True, blank=True)
    taken_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+")
    #: Set as well when it was taken from an on-call mail.
    taken_by_contact = models.ForeignKey(
        "api.Contact", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    taken_by_name = models.CharField(max_length=255, blank=True, default="")
    solved_at = models.DateTimeField(null=True, blank=True)
    solved_text = models.TextField(blank=True, default="")
    #: For everybody who may know of the problem.
    public_message = models.TextField(blank=True, default="")
    message_at = models.DateTimeField(null=True, blank=True)
    merged_into = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="merged")

    class Meta:
        verbose_name = "problem"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_problem_tenant_number"),
        ]
        indexes = [
            models.Index(fields=["tenant", "-created_at"]),
            models.Index(fields=["object_type", "object_id"]),
            models.Index(fields=["tenant"], name="problem_open",
                         condition=models.Q(status__in=["new", "taken"])),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.object_name}".strip()

    @property
    def code(self) -> str:
        return f"P-{self.number}"

    @property
    def opened_at(self):
        """As an alert calls it (oncall.steps)."""
        return self.created_at

    @property
    def is_open(self) -> bool:
        return self.status in self.OPEN

    @property
    def protected_label(self) -> str:
        # Whoever deletes a team may not know of the problem: no number.
        return "reported problems"

    def first_report(self):
        return self.reports.order_by("created_at", "number").first()


class ProblemReport(models.Model):
    """What one person reported. Not in the change log: these are their words."""

    DANBYTE = "danbyte"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name="reports")
    #: What the reporter calls it. The first report has the number of the problem.
    number = models.PositiveIntegerField(editable=False)
    # Kept apart from the problem's: a merge puts reports on another object's.
    object_type = models.CharField(max_length=32, choices=KIND_CHOICES)
    object_id = models.UUIDField()
    object_name = models.CharField(max_length=255, blank=True, default="")
    #: The rule of that object at the time. Whoever may not know of its problems
    #: doesn't after a merge either (problems.known).
    rule = models.ForeignKey(
        ProblemRule, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    #: Who has it, as far as the reporter knows: not that an earlier report had
    #: been handed to another team before.
    team_name = models.CharField(max_length=128, blank=True, default="", db_default="")
    source = models.CharField(max_length=16, default=DANBYTE)
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=forget_person, null=True, blank=True,
        related_name="problem_reports")
    reporter_name = models.CharField(max_length=255, blank=True, default="")
    reporter_email = models.CharField(max_length=254, blank=True, default="")
    text = models.TextField(blank=True, default="")
    affected = models.CharField(max_length=10, choices=AFFECTED, default=ME)
    since = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    #: The reporter said that it works again, while others still have it.
    works_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "problem report"
        ordering = ["created_at", "number"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_problemreport_number"),
        ]
        indexes = [
            models.Index(fields=["object_type", "object_id"]),
            models.Index(fields=["reporter", "-created_at"]),
        ]

    def __str__(self) -> str:
        return self.code

    @property
    def code(self) -> str:
        return f"P-{self.number}"


class ProblemEvent(models.Model):
    """The timeline of a problem. The team reads all of it; a reporter reads
    only what was asked of them and what they answered."""

    REPORTED, JOINED, RAISED, TAKEN = "reported", "joined", "raised", "taken"
    HANDED_OVER, ASKED, REPLIED, NOTE = "handed_over", "asked", "replied", "note"
    MESSAGE, SOLVED, NOT_A_PROBLEM = "message", "solved", "not_a_problem"
    MERGED, REOPENED, WORKS = "merged", "reopened", "works"
    SUSPECTED, NOT_SUSPECTED, AT_FAULT = "suspected", "not_suspected", "at_fault"
    SET_MADE, SET_LINKED, SET_UNLINKED = "set_made", "set_linked", "set_unlinked"
    SET_MERGED, SET_UNDONE = "set_merged", "set_undone"
    KINDS = [
        (REPORTED, "Reported"), (JOINED, "Reported again"), (RAISED, "Everybody is affected"),
        (TAKEN, "Taken"), (HANDED_OVER, "Handed over"), (ASKED, "Asked"),
        (REPLIED, "Answered"), (NOTE, "Note"), (MESSAGE, "Message for everybody"),
        (SOLVED, "Solved"), (NOT_A_PROBLEM, "Not a problem"), (MERGED, "Merged"),
        (REOPENED, "Reopened"), (WORKS, "Works again"), (SUSPECTED, "Suspected"),
        (NOT_SUSPECTED, "No longer suspected"), (AT_FAULT, "At fault"),
        (SET_MADE, "Change set made"), (SET_LINKED, "Change set linked"),
        (SET_UNLINKED, "Change set unlinked"), (SET_MERGED, "Change set merged"),
        (SET_UNDONE, "Change set undone"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=16, choices=KINDS)
    created_at = models.DateTimeField(default=timezone.now)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+")
    actor_name = models.CharField(max_length=255, blank=True, default="")
    #: The report it is about. A question without one is for every reporter.
    report = models.ForeignKey(
        ProblemReport, on_delete=models.CASCADE, null=True, blank=True, related_name="events")
    #: The reports a question to everybody is for. A merge brings others.
    asked_of = ArrayField(models.UUIDField(), default=list, db_default=[], blank=True, editable=False)
    #: The set it is about. Its name is never in the text: not every reader may
    #: know it (problems.sets).
    change_set = models.ForeignKey(
        "planning.ChangeSet", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    text = models.TextField(blank=True, default="")

    class Meta:
        verbose_name = "problem event"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["problem", "created_at"])]

    def __str__(self) -> str:
        return self.get_kind_display()


class ProblemPart(models.Model):
    """An object the team named on a problem: in a note, as suspected, or as what
    was at fault. Three marks, for they mean three things. One row for each
    object as it was called then (:mod:`problems.parts`).

    Not in the change log: the timeline keeps it, and shows a name only to who
    may view the object."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name="parts")
    object_type = models.CharField(max_length=32)
    object_id = models.UUIDField()
    # As it was when it was named; all of it outlives the object.
    name = models.CharField(max_length=255)
    version = models.CharField(max_length=64, blank=True, default="", db_default="")
    #: Its site: who may view its kind there reads the name when it is deleted.
    at_site = models.UUIDField(null=True, blank=True)
    #: The device or virtual machine it is on.
    host_type = models.CharField(max_length=32, blank=True, default="", db_default="")
    host_id = models.UUIDField(null=True, blank=True)
    host_name = models.CharField(max_length=255, blank=True, default="", db_default="")
    #: What it is one of: the type of a device or module, an installed application.
    of_type = models.CharField(max_length=32, blank=True, default="", db_default="")
    of_id = models.UUIDField(null=True, blank=True)
    noted = models.BooleanField(default=False, db_default=False)
    suspected = models.BooleanField(default=False, db_default=False)
    at_fault = models.BooleanField(default=False, db_default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "part of a problem"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["problem", "object_type", "object_id", "name", "version"],
                name="uniq_problempart"),
        ]
        indexes = [
            models.Index(fields=["object_type", "object_id"]),
            models.Index(fields=["host_type", "host_id"]),
            models.Index(fields=["of_type", "of_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} {self.version}".strip()


class ProblemChangeSet(models.Model):
    """A change set that is to fix a problem (:mod:`problems.sets`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    problem = models.ForeignKey(Problem, on_delete=models.CASCADE, related_name="change_sets")
    change_set = models.ForeignKey(
        "planning.ChangeSet", on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "change set of a problem"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["problem", "change_set"], name="uniq_problemchangeset"),
        ]

    def __str__(self) -> str:
        return f"{self.problem_id} {self.change_set_id}"


def closed_by(problems) -> set:
    """``(problem, contact)`` of who closed them, so they don't hear of it."""
    from api.models import Contact

    who = set(ProblemEvent.objects.filter(
        problem__in=problems, actor__isnull=False,
        kind__in=[ProblemEvent.SOLVED, ProblemEvent.NOT_A_PROBLEM, ProblemEvent.WORKS],
    ).values_list("problem", "actor"))
    contacts = dict(Contact.objects.filter(
        user__in={user for _p, user in who}).values_list("user", "pk")) if who else {}
    return {(problem, contacts[user]) for problem, user in who if user in contacts}


class ProblemSettings(SettingsRow):
    """The tenant's settings. No row: the defaults."""

    VISIBLE = [(ALL, "Everybody who can see the object"),
               (SOME, "Only the team and chosen groups")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="problem_settings")
    visible = models.CharField(max_length=4, choices=VISIBLE, default=ALL)
    visible_groups = models.ManyToManyField("auth.Group", blank=True, related_name="+")
    keep_closed_months = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Closed problems are deleted after this. Empty = kept.")

    class Meta:
        verbose_name = "problem settings"
        verbose_name_plural = "problem settings"

    def __str__(self) -> str:
        return "Problem settings"

    @classmethod
    def of(cls, tenant) -> ProblemSettings:
        return cls.objects.filter(tenant=tenant).first() or cls(tenant=tenant)
