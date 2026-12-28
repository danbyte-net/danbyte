"""On-call schedules (#245): teams, their rotations and shifts, time away, what
really happened, and who was asked about which alert.

Who is on call is never stored: :mod:`oncall.schedule` works it out from these
rows. Only the past is kept, as :class:`OnCallTurn`, so a later change to a
rotation doesn't rewrite it.

docs/architecture/on-call.md
"""
from __future__ import annotations

import datetime as dt
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.deletion import CASCADE, SET_NULL, ProtectedError
from django.utils import timezone

from api.models import NumIdMixin
from core.models import CustomFieldsMixin, TaggableMixin, Tenant, TimestampedModel


def _split(collector, field, sub_objs, using, still, over) -> None:
    """Refuse the delete for the rows in ``still``; hand the rest to ``over``."""
    held = list(still(sub_objs.using(using)))
    if held:
        raise ProtectedError(f"On-call still needs this {field.remote_field.model.__name__}.",
                             set(held))
    over(collector, field, sub_objs, using)


def protect_until_over(collector, field, sub_objs, using) -> None:
    """``on_delete`` for a planned shift: it holds its contact until it is over."""
    _split(collector, field, sub_objs, using,
           lambda rows: rows.filter(end__gt=timezone.now()), CASCADE)


def protect_cover_until_over(collector, field, sub_objs, using) -> None:
    """The same for whoever covers time away; the time away itself stays."""
    _split(collector, field, sub_objs, using,
           lambda rows: rows.filter(end__gt=timezone.now()), SET_NULL)


def protect_while_used(collector, field, sub_objs, using) -> None:
    """``on_delete`` for a member: held until a newer rotation has taken over.
    Two days on, it has in every time zone."""
    def still(rows):
        newer = OnCallRotation.objects.filter(
            team=models.OuterRef("rotation__team"), name=models.OuterRef("rotation__name"),
            starts_on__gt=models.OuterRef("rotation__starts_on"),
            starts_on__lt=timezone.now().date() - dt.timedelta(days=1))
        return rows.filter(~models.Exists(newer)).select_related("rotation__team")

    _split(collector, field, sub_objs, using, still, CASCADE)


class OnCallTeam(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    WAIT, FALLBACK = "wait", "fallback"
    OUTSIDE_HOURS = [(WAIT, "Wait until the hours begin"), (FALLBACK, "Use the fallback")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="oncall_teams")
    owning_site = models.ForeignKey(
        "api.Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="Set = the team of that site (enhanced site separation); "
        "empty = the whole tenant.",
    )
    name = models.CharField(max_length=128)
    color = models.CharField(max_length=7, blank=True, default="")
    description = models.TextField(blank=True, default="")
    timezone = models.CharField(
        max_length=64, blank=True, default="",
        help_text="IANA time zone of the handovers and hours. Empty = the tenant's.",
    )
    fallback = models.ForeignKey(
        "api.Contact", on_delete=models.PROTECT, related_name="oncall_fallback_of",
        help_text="Who is asked when nobody else can be.",
    )
    hours = models.JSONField(
        default=dict, blank=True,
        help_text="Weekly hours of the team, keyed 0 (Mon) to 6 (Sun). Empty = always.",
    )
    outside_hours = models.CharField(max_length=8, choices=OUTSIDE_HOURS, default=WAIT)
    step_minutes = models.PositiveSmallIntegerField(
        default=15, validators=[MinValueValidator(1), MaxValueValidator(1440)],
        help_text="Minutes without an answer before the next person.",
    )
    second = models.ForeignKey(
        "api.Contact", on_delete=models.PROTECT, null=True, blank=True,
        related_name="oncall_second_of",
        help_text="Who is asked after the standby, or after the person on call when "
        "there is none. Empty = the next in the rotation.",
    )
    skip_second = models.BooleanField(
        default=False, db_default=False,
        help_text="Go straight to the fallback instead.",
    )
    handover_mail = models.BooleanField(
        default=True, db_default=True,
        help_text="Mail the person whose turn begins.",
    )
    before_mail = models.BooleanField(
        default=False, db_default=False,
        help_text="Mail the person the day before the turn.",
    )
    end_mail = models.BooleanField(
        default=False, db_default=False,
        help_text="Mail the person whose turn is over.",
    )
    workday_mails = models.BooleanField(
        default=False, db_default=False,
        help_text="Send the mails about turns in the working hours of the person only. "
        "Mails about alerts are always sent at once.",
    )

    self_away = models.BooleanField(
        default=False, db_default=False,
        help_text="People can say themselves that they can't be on call. Alerts then go to "
        "the standby, or else to the fallback.",
    )
    holiday_calendar = models.ForeignKey(
        "monitoring.HolidayCalendar", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="oncall_teams",
        help_text="Its days are shown on the calendar, and are no workdays for mails about "
        "turns.",
    )

    class Meta:
        verbose_name = "on-call team"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_oncallteam_tenant_name"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def protected_label(self) -> str:
        return f"on-call team {self.name}"


class OnCallRotation(TimestampedModel):
    """The order of a team from ``starts_on`` until the next rotation with the
    same name starts. Rotations with other names, such as one for the day and one
    for the night, count beside it, each in its own hours."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    team = models.ForeignKey(OnCallTeam, on_delete=models.CASCADE, related_name="rotations")
    name = models.CharField(max_length=64, blank=True, default="", db_default="")
    hours = models.JSONField(
        default=dict, blank=True, db_default={},
        help_text="Weekly hours in which it counts, keyed 0 (Mon) to 6 (Sun), on the clock "
        "of the team. Empty = always.",
    )
    starts_on = models.DateField()
    handover_time = models.TimeField(default=dt.time(8))
    turn_days = models.PositiveSmallIntegerField(
        default=7, validators=[MinValueValidator(1), MaxValueValidator(90)])

    class Meta:
        verbose_name = "on-call rotation"
        ordering = ["starts_on"]
        constraints = [
            models.UniqueConstraint(fields=["team", "name", "starts_on"],
                                    name="uniq_oncallrotation_team_start"),
        ]

    def __str__(self) -> str:
        return f"{self.name or 'Rotation'} from {self.starts_on}"

    @property
    def member_contacts(self) -> list:
        """The contacts in their order."""
        return [m.contact for m in self.members.all()]


class OnCallMember(models.Model):
    """A place in a rotation. Written as a list through the rotation."""

    rotation = models.ForeignKey(OnCallRotation, on_delete=models.CASCADE, related_name="members")
    contact = models.ForeignKey("api.Contact", on_delete=protect_while_used, related_name="+")
    position = models.PositiveSmallIntegerField()
    standby = models.ForeignKey(
        "api.Contact", on_delete=protect_while_used, null=True, blank=True, related_name="+",
        help_text="Is asked when this person doesn't acknowledge in their turn.",
    )

    class Meta:
        verbose_name = "on-call member"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["rotation", "contact"], name="uniq_oncallmember"),
        ]

    def __str__(self) -> str:
        return f"Place {self.position + 1}"

    @property
    def protected_label(self) -> str:
        return self.rotation.team.protected_label


class OnCallShift(TimestampedModel):
    """One person planned by hand. A cover wins over an ordinary shift."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    team = models.ForeignKey(OnCallTeam, on_delete=models.CASCADE, related_name="shifts")
    contact = models.ForeignKey("api.Contact", on_delete=protect_until_over, related_name="+")
    start = models.DateTimeField()
    end = models.DateTimeField()
    is_cover = models.BooleanField(default=False)
    note = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        verbose_name = "on-call shift"
        ordering = ["start"]
        indexes = [models.Index(fields=["team", "end"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(end__gt=models.F("start")),
                                   name="oncallshift_ends_after_start"),
        ]

    def __str__(self) -> str:
        return f"{'Cover' if self.is_cover else 'Shift'} from {self.start:%Y-%m-%d %H:%M}"

    @property
    def protected_label(self) -> str:
        return self.team.protected_label


class OnCallAbsence(NumIdMixin, TimestampedModel):
    """Somebody is away: in every team they are in, or only in ``team``."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="oncall_absences")
    contact = models.ForeignKey("api.Contact", on_delete=models.CASCADE, related_name="+")
    start = models.DateTimeField()
    end = models.DateTimeField()
    cover = models.ForeignKey(
        "api.Contact", on_delete=protect_cover_until_over, null=True, blank=True,
        related_name="+", help_text="Takes over. Empty = the next in the rotation.",
    )
    team = models.ForeignKey(
        OnCallTeam, on_delete=models.CASCADE, null=True, blank=True, related_name="+",
        help_text="Empty = every team.")
    skip_next = models.BooleanField(
        default=False, db_default=False,
        help_text="Without a cover the standby takes over, and never the next in the rotation. "
        "Without a standby, alerts go to the fallback.")
    note = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        verbose_name = "on-call absence"
        ordering = ["start"]
        indexes = [models.Index(fields=["tenant", "end"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(end__gt=models.F("start")),
                                   name="oncallabsence_ends_after_start"),
        ]

    def __str__(self) -> str:
        # Not who: the change log keeps this text, and shows the person apart.
        return f"Away {self.start:%Y-%m-%d} to {self.end:%Y-%m-%d}"

    @property
    def protected_label(self) -> str:
        return f"time away from {self.start:%Y-%m-%d} to {self.end:%Y-%m-%d}"


class OnCallHandOver(TimestampedModel):
    """Somebody lets go of their own turn. They ask another person of the team,
    and nothing changes until that person accepts (:mod:`oncall.handover`). Or
    they are away at once, with an ``absence`` and no ``contact``
    (:mod:`oncall.stepaway`)."""

    OPEN, ACCEPTED, DECLINED = "open", "accepted", "declined"
    WITHDRAWN, ENDED = "withdrawn", "ended"
    AWAY, BACK = "away", "back"
    STATES = [
        (OPEN, "Open"), (ACCEPTED, "Accepted"), (DECLINED, "Declined"),
        (WITHDRAWN, "Withdrawn"), (ENDED, "Ended"), (AWAY, "Away"), (BACK, "Back"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    team = models.ForeignKey(OnCallTeam, on_delete=models.CASCADE, related_name="hand_overs")
    asker = models.ForeignKey(
        "api.Contact", on_delete=models.CASCADE, related_name="+", help_text="Whose turn it is.")
    contact = models.ForeignKey(
        "api.Contact", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
        help_text="Who is asked.")
    absence = models.ForeignKey(
        OnCallAbsence, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    start = models.DateTimeField()
    end = models.DateTimeField()
    note = models.CharField(max_length=255, blank=True, default="")
    state = models.CharField(max_length=10, choices=STATES, default=OPEN)
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "on-call hand-over"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["team"], name="oncallhandover_open",
                         condition=models.Q(state="open")),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(end__gt=models.F("start")),
                                   name="oncallhandover_ends_after_start"),
        ]

    def __str__(self) -> str:
        return f"Hand-over from {self.start:%Y-%m-%d %H:%M}, {self.state}"


class OnCallTurn(models.Model):
    """What really happened, written every minute by :mod:`oncall.turns`. One row
    for as long as the same answer held; ``end`` moves on while it does."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    team = models.ForeignKey(OnCallTeam, on_delete=models.CASCADE, related_name="turns")
    start = models.DateTimeField()
    end = models.DateTimeField()
    state = models.CharField(max_length=12)
    contact = models.ForeignKey(
        "api.Contact", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    #: The name at the time; it outlives the contact.
    contact_name = models.CharField(max_length=128, blank=True, default="")
    source = models.CharField(max_length=12, blank=True, default="")
    reason = models.CharField(max_length=12, blank=True, default="")
    #: Kept as an id: the shift may be deleted since.
    shift_id = models.UUIDField(null=True, blank=True)
    instead_of = models.ForeignKey(
        "api.Contact", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    instead_of_name = models.CharField(max_length=128, blank=True, default="")
    #: The name of its rotation.
    rotation = models.CharField(max_length=64, blank=True, default="", db_default="")

    class Meta:
        verbose_name = "on-call turn"
        ordering = ["start"]
        constraints = [
            models.UniqueConstraint(fields=["team", "start"], name="uniq_oncallturn_team_start"),
        ]

    def __str__(self) -> str:
        return f"{self.state} from {self.start:%Y-%m-%d %H:%M}"


class About:
    """What a row is about: an alert, or a problem somebody reported."""

    @property
    def subject(self):
        return self.problem if self.alert_id is None else self.alert

    @property
    def subject_id(self):
        return self.problem_id if self.alert_id is None else self.alert_id


class OnCallAlert(About, models.Model):
    """How far one team is with one alert or problem (:mod:`oncall.steps`)."""

    WAITING, STOPPED, DONE, OVER = "waiting", "stopped", "done", "over"
    STATES = [
        (WAITING, "Waiting"), (STOPPED, "Stopped"), (DONE, "Done"), (OVER, "Over"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    alert = models.ForeignKey(
        "monitoring.Alert", on_delete=models.CASCADE, null=True, blank=True,
        related_name="oncall_rows")
    problem = models.ForeignKey(
        "problems.Problem", on_delete=models.CASCADE, null=True, blank=True,
        related_name="oncall_rows")
    team = models.ForeignKey(OnCallTeam, on_delete=models.CASCADE, related_name="alert_rows")
    #: ``done``: everybody was asked. ``over``: the alert is resolved, or the
    #: problem is closed or with another team.
    state = models.CharField(max_length=8, choices=STATES, default=WAITING)
    #: The last step taken: 1 the person on call, 2 the standby, 3 the second,
    #: 4 the fallback.
    step = models.PositiveSmallIntegerField(default=0)
    #: Goes up each time the steps start again.
    round = models.PositiveSmallIntegerField(default=1)
    round_at = models.DateTimeField(null=True, blank=True)
    next_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    #: The steps started again for the person of the next turn, which happens
    #: once, or it is too late for that.
    handed_over = models.BooleanField(default=False, db_default=False)

    class Meta:
        verbose_name = "on-call alert"
        constraints = [
            models.UniqueConstraint(fields=["alert", "team"], name="uniq_oncallalert_alert_team"),
            models.UniqueConstraint(
                fields=["problem", "team"], name="uniq_oncallalert_problem_team"),
            models.CheckConstraint(
                name="oncallalert_one_subject",
                condition=models.Q(alert__isnull=False, problem__isnull=True)
                | models.Q(alert__isnull=True, problem__isnull=False)),
        ]
        indexes = [
            models.Index(fields=["tenant"], name="oncallalert_open",
                         condition=~models.Q(state="over")),
        ]

    def __str__(self) -> str:
        return f"Step {self.step}, {self.state}"


class AlertDelivery(About, models.Model):
    """A message to one person: what it is about, and what became of it. Those of
    one mail share its ``link_hash``. Written before the mail is sent, so a stop
    in between loses nothing (:mod:`oncall.steps`)."""

    ON_CALL, STANDBY, SECOND = "on_call", "standby", "second"
    FALLBACK, GAP = "fallback", "gap"
    RESOLVED, ROOT_CAUSE, HANDOVER, TEST = "resolved", "root_cause", "handover", "test"
    BEFORE, ENDED, CHANGED = "before", "ended", "changed"
    #: About a hand-over: the question, the answer, and one that needed none.
    ASKED, ANSWERED, GIVEN = "asked", "answered", "given"
    #: Somebody can't be on call, and is back.
    AWAY, BACK = "away", "back"
    REASONS = [
        (ON_CALL, "On call"), (STANDBY, "Standby"), (SECOND, "Second"), (FALLBACK, "Fallback"),
        (GAP, "Nobody on call"), (RESOLVED, "Resolved"), (ROOT_CAUSE, "Root cause"),
        (HANDOVER, "Handover"), (TEST, "Test"), (BEFORE, "Day before"), (ENDED, "End of turn"),
        (CHANGED, "Take-over"), (ASKED, "Hand-over: question"),
        (ANSWERED, "Hand-over: answer"), (GIVEN, "Hand-over"),
        (AWAY, "Away"), (BACK, "Back"),
    ]
    QUEUED, SENDING, SENT, FAILED, SKIPPED = "queued", "sending", "sent", "failed", "skipped"
    STATUSES = [
        (QUEUED, "Not sent yet"), (SENDING, "Sending"), (SENT, "Sent"), (FAILED, "Failed"),
        (SKIPPED, "Skipped"),
    ]
    #: On its way or there.
    LIVE = (QUEUED, SENDING, SENT)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    team = models.ForeignKey(OnCallTeam, on_delete=models.CASCADE, related_name="deliveries")
    alert = models.ForeignKey(
        "monitoring.Alert", on_delete=models.CASCADE, null=True, blank=True,
        related_name="oncall_deliveries")
    problem = models.ForeignKey(
        "problems.Problem", on_delete=models.CASCADE, null=True, blank=True,
        related_name="oncall_deliveries")
    incident = models.ForeignKey(
        "monitoring.RootCauseIncident", on_delete=models.CASCADE, null=True, blank=True,
        related_name="+")
    hand_over = models.ForeignKey(
        OnCallHandOver, on_delete=models.SET_NULL, null=True, blank=True, related_name="mails")
    contact = models.ForeignKey(
        "api.Contact", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    #: Name and address at the time.
    contact_name = models.CharField(max_length=128, blank=True, default="")
    address = models.CharField(max_length=254, blank=True, default="")
    reason = models.CharField(max_length=12, choices=REASONS)
    #: With ``round`` that of the :class:`OnCallAlert`. Empty: not one of the steps.
    step = models.PositiveSmallIntegerField(null=True, blank=True)
    round = models.PositiveSmallIntegerField(default=1)
    #: Of a mail about a turn: when it begins, for ENDED when it
    #: ended, for CHANGED when somebody took over or gave it back, for ANSWERED
    #: and GIVEN when the other person's turn begins, for AWAY when this person
    #: begins to get the alerts (empty: somebody else does), for BACK until when.
    turn_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=8, choices=STATUSES, default=QUEUED)
    error = models.CharField(max_length=300, blank=True, default="")
    tries = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    claimed_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    #: SHA-256 of the token in the acknowledge link of the mail.
    link_hash = models.CharField(max_length=64, blank=True, default="", editable=False)

    class Meta:
        verbose_name = "on-call delivery"
        verbose_name_plural = "on-call deliveries"
        ordering = ["-created_at"]
        constraints = [
            # Whatever the code does: one step of an alert goes out once.
            models.UniqueConstraint(
                fields=["alert", "team", "round", "step"], name="uniq_alertdelivery_step",
                condition=models.Q(step__isnull=False, status__in=["queued", "sending", "sent"])),
            models.UniqueConstraint(
                fields=["problem", "team", "round", "step"], name="uniq_problemdelivery_step",
                condition=models.Q(problem__isnull=False, step__isnull=False,
                                   status__in=["queued", "sending", "sent"])),
            # None of them: a turn or a test.
            models.CheckConstraint(
                name="alertdelivery_one_subject",
                condition=models.Q(alert__isnull=True, problem__isnull=True)
                | models.Q(alert__isnull=True, incident__isnull=True)
                | models.Q(problem__isnull=True, incident__isnull=True)),
        ]
        indexes = [
            models.Index(fields=["team", "-created_at"]),
            models.Index(fields=["tenant", "contact", "claimed_at"]),
            models.Index(fields=["link_hash"], name="alertdelivery_link",
                         condition=~models.Q(link_hash="")),
            models.Index(fields=["tenant"], name="alertdelivery_open",
                         condition=models.Q(status__in=["queued", "sending"])),
        ]

    def __str__(self) -> str:
        return f"{self.get_reason_display()}, {self.status}"


class ChannelPost(models.Model):
    """A message to a Teams channel about a turn that began at ``at``, or about a
    problem the team was asked about then. Kept so that it goes out once
    (:mod:`oncall.teams`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    channel = models.ForeignKey(
        "monitoring.NotificationChannel", on_delete=models.CASCADE, related_name="+")
    team = models.ForeignKey(OnCallTeam, on_delete=models.CASCADE, related_name="+")
    problem = models.ForeignKey(
        "problems.Problem", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "on-call channel message"
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "team", "problem", "at"], name="uniq_channelpost",
                nulls_distinct=False),
        ]


class CalendarLink(models.Model):
    """The calendar link of one person: to the shifts of ``team``, or to their own
    in every team of the tenant. A calendar program can't sign in, so the link
    itself is the key (:mod:`oncall.feed`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="oncall_calendar_links")
    team = models.ForeignKey(
        OnCallTeam, on_delete=models.CASCADE, null=True, blank=True, related_name="+",
        help_text="Empty = the person's own shifts.")
    #: SHA-256 of the key. The key itself is shown once, when it is made.
    key_hash = models.CharField(max_length=64, unique=True, editable=False)
    made_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "on-call calendar link"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user", "team"], name="uniq_calendarlink",
                                    nulls_distinct=False),
        ]

    def __str__(self) -> str:
        return f"Calendar link from {self.made_at:%Y-%m-%d}"
