"""Alerts to the person on call (#245): who is asked, when, and the sending.

An alert that passes a mail channel with on-call teams gets an
:class:`~oncall.models.OnCallAlert` per team. Step 1 asks the person on call,
step 2 their standby, step 3 the second, step 4 the fallback. A step without
anybody is passed over; a gap goes to the standby, then the fallback.

Two parts, so that nothing is sent while the database is held:

* **Planning** (:func:`_plan`) decides under one lock per tenant and writes each
  message as a queued :class:`~oncall.models.AlertDelivery`. A database
  constraint keeps a step from being written twice.
* **Sending** (:func:`deliver`) claims all that is queued for one person in a
  short transaction, sends one mail outside of it, and writes down what became
  of it. Nobody gets a second mail within :data:`SPACING`.

A process that dies between the two leaves a claimed message. After
:data:`LEASE` it is sent again: rather one mail twice than none.

A problem that a user reported (:mod:`problems`) goes through the same steps, for
the team of its rule. It is acknowledged when somebody takes it, and waits for the
hours of its rule. What is only about alerts - channels, silences, flapping, root
causes - doesn't touch it.

:func:`begin` and :func:`settle` are called by the alert engine, :func:`run_all`
every minute by the alert_maintenance job. docs/architecture/on-call.md
"""
from __future__ import annotations

import datetime as dt
import logging
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from django.db import connection, transaction
from django.db.models import (
    BooleanField,
    Exists,
    ExpressionWrapper,
    F,
    Max,
    OuterRef,
    Q,
    prefetch_related_objects,
)
from django.utils import timezone

from auth_api.avatars import avatar_for
from core.models import Tenant
from core.tags import TAGS
from core.tenant_lock import leave_out

from . import roster, workday
from . import schedule as sc
from .models import AlertDelivery as Delivery
from .models import OnCallAlert, OnCallTeam

log = logging.getLogger("oncall.steps")

#: One mail per person and minute. A little less, so that a job that starts a
#: moment early doesn't wait for the next one.
SPACING = dt.timedelta(seconds=55)
#: After this a claimed message counts as left behind by a process that died.
#: Longer than any mail server may take.
LEASE = dt.timedelta(minutes=5)
#: How often one message is tried when it is this message that fails. A mail
#: server that doesn't answer is tried for as long as the alert is open.
MAX_TRIES = 3
#: When nobody could be reached, the steps start again after this.
NOBODY = dt.timedelta(hours=1)
#: How long after its moment a mail about a turn still goes out.
TURN_WINDOW = dt.timedelta(minutes=60)
#: A turn that begins sooner than this gets no mail the day before.
TOO_SHORT = dt.timedelta(minutes=60)
#: How far back and ahead turns are looked at: over a week without a workday.
TURN_LOOK = dt.timedelta(days=9)
#: A mail to the person on call this fresh keeps the same alert out of the
#: ordinary mail of the channel to the same address.
FRESH = dt.timedelta(minutes=2)
#: A message that waited this long is looked at again before it goes out.
DELAYED = dt.timedelta(minutes=1)
#: The end of an alert waits this long for others, or for any other mail to the
#: person. That of a reported problem doesn't.
RESOLVED_WAIT = dt.timedelta(minutes=5)
#: The longest wait for the hours of a team to start before looking again.
AHEAD = dt.timedelta(days=8)

#: The step of the fallback. Nobody comes after it.
LAST = 4

ASKING = (Delivery.ON_CALL, Delivery.STANDBY, Delivery.SECOND, Delivery.FALLBACK, Delivery.GAP)
WHY_NOT = {sc.ACCOUNT_OFF: "The account is turned off.", sc.NO_EMAIL: "No email address.",
           sc.NO_ACCESS: "The account may not open this tenant."}
ABOUT_TURNS = (Delivery.BEFORE, Delivery.HANDOVER, Delivery.ENDED)
MAILS_TURNS = Q(before_mail=True) | Q(handover_mail=True) | Q(end_mail=True)
WAITS, OFF_DUTY = "outside the hours of the team", "no longer on call"
ALREADY = "Already has this alert from another team."

_told_already: ContextVar[bool] = ContextVar("oncall_told_already", default=False)


# ─── what every part asks ────────────────────────────────────────────────────

@contextmanager
def _locked(tenant_id):
    """One planner or claimer per tenant at a time. Held for a few queries,
    never while a mail is sent."""
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 245))",
                        [str(tenant_id)])
        yield


def mail_on(tenant_id) -> bool:
    from core.effective_settings import mail_works

    return mail_works(tenant_id)


def why_no_mail(tenant_id) -> str:
    from core.effective_settings import effective_email

    return ("There is no mail server." if effective_email(tenant_id).email_enabled
            else "Email is turned off.")


def _open_tenant(tenant_id) -> bool:
    return leave_out(Tenant.objects.filter(pk=tenant_id, is_active=True), "pk").exists()


def teams_with_mail(tenant_id):
    """The teams on an enabled mail channel."""
    from monitoring.models import NotificationChannel

    return OnCallTeam.objects.filter(tenant_id=tenant_id).filter(Exists(
        NotificationChannel.objects.filter(
            tenant_id=tenant_id, enabled=True, kind="email", oncall_teams=OuterRef("pk"))))


def channel_kinds(tenant_id) -> dict:
    """``{team id: the kinds of enabled channels that tell it of alerts}``."""
    from monitoring.models import NotificationChannel

    out = defaultdict(set)
    for team, kind in NotificationChannel.objects.filter(
            tenant_id=tenant_id, enabled=True, oncall_teams__isnull=False,
    ).values_list("oncall_teams", "kind"):
        out[team].add(kind)
    return out


def _channels(tenant_id) -> list:
    from monitoring.channel_filters import ids_of, with_filters
    from monitoring.models import NotificationChannel

    rows = with_filters(NotificationChannel.objects.filter(
        tenant_id=tenant_id, enabled=True, kind="email", oncall_teams__isnull=False,
    ).distinct().select_related("match_prefix", "match_ip"))
    return [c for c in rows if ids_of(c, "team_ids")]


def who_now(team, rules, span, moment) -> tuple | None:
    """``(contact id, reason)`` a message to ``team`` goes to at ``moment``, as
    step 1 of an alert does. None outside the hours of a team that waits."""
    if span.state == sc.ON:
        return span.contact, Delivery.ON_CALL
    if span.state == sc.GAP:
        standby = rules.standby(moment)
        if standby is not None and standby not in rules.unreachable:
            return standby, Delivery.STANDBY
        return rules.last_resort(team.fallback_id, moment), Delivery.GAP
    if team.outside_hours == team.FALLBACK:
        return rules.last_resort(team.fallback_id, moment), Delivery.FALLBACK
    return None


def who_gets(team, rules, span, now) -> list[dict]:
    """Who gets the alerts in a gap that isn't over: ``[{"contact": id, "role",
    "start", "end"}]``, more than one when that changes before its end."""
    start = max(span.start, now)
    if span.state != sc.GAP or span.end <= start:
        return []
    out: list[dict] = []
    for a, b, _open in rules._pieces(start, span.end):
        contact, reason = who_now(team, rules, span, a)
        role = "standby" if reason == Delivery.STANDBY else "fallback"
        if out and (out[-1]["contact"], out[-1]["role"]) == (contact, role):
            out[-1]["end"] = b
        else:
            out.append({"contact": contact, "role": role, "start": a, "end": b})
    return out


def _over(subject) -> bool:
    """A resolved alert, or a closed problem."""
    return not subject.is_open if hasattr(subject, "is_open") else subject.status != "firing"


def _acknowledged(subject) -> bool:
    """Somebody has the alert, or took the problem."""
    return (subject.taken_at if hasattr(subject, "is_open") else subject.acknowledged_at) is not None


def _about(ids) -> Q:
    """The rows about these alerts and problems."""
    ids = list(ids)
    return Q(alert__in=ids) | Q(problem__in=ids)


def _quiet_until(row, zone, moment) -> dt.datetime | None:
    """Until when nobody is asked about a problem, by the hours of its rule and
    its team."""
    if row.problem_id is None:
        return None
    from problems.when import quiet_until

    return quiet_until(row.problem.rule, row.team, row.problem.affected, zone, moment)


def _message(tenant_id, team, contacts, contact_id, reason, **more) -> Delivery:
    contact = contacts.get(contact_id)
    return Delivery(
        tenant_id=tenant_id, team=team, contact=contact, reason=reason,
        contact_name=getattr(contact, "name", ""), address=getattr(contact, "email", ""), **more)


# ─── the next step of one alert ──────────────────────────────────────────────

@dataclass
class Ask:
    """Whom the next step asks. ``skipped``: who should have been, but can't be
    reached, as ``(step, contact id, reason, why)``. No ``contact``: nobody is
    left. ``wait``: not before this moment."""

    contact: object = None
    step: int = LAST
    reason: str = Delivery.FALLBACK
    skipped: list = field(default_factory=list)
    wait: dt.datetime | None = None


class Book:
    """The rules of some teams, asked about many alerts at a few moments."""

    def __init__(self, teams, now):
        self.now = now
        self.roster = roster.load(teams, now, now + AHEAD)
        self._spans: dict = {}

    @property
    def contacts(self) -> dict:
        return self.roster.contacts

    def span(self, team, moment) -> sc.Span:
        key = (team.pk, moment)
        if key not in self._spans:
            self._spans[key] = self.roster.rules[team.pk].spans(moment, self.now + AHEAD * 2)[0]
        return self._spans[key]

    def ask(self, row, past, moment) -> Ask:
        """The next step of one alert or problem."""
        wait = _quiet_until(row, self.roster.rules[row.team_id].zone, moment)
        if wait is not None:
            return Ask(wait=wait)
        return self.next(row.team, row.step, *past.of(row), moment)

    def off_duty(self, d, reasons, moment) -> str:
        """Why the person of message ``d``, who was asked for ``reasons``, is
        left alone at ``moment``. "" when they aren't."""
        rules, span = self.roster.rules[d.team_id], self.span(d.team, moment)
        if _quiet_until(d, rules.zone, moment) is not None or (
                span.state == sc.OFF_HOURS and d.team.outside_hours == d.team.WAIT):
            return WAITS
        on, standby = span.contact if span.state == sc.ON else None, rules.standby(moment)
        stay = {
            Delivery.ON_CALL: (on,), Delivery.STANDBY: (on, standby),
            Delivery.ROOT_CAUSE: (on, standby, rules.last_resort(d.team.fallback_id, moment))}
        return "" if any(r not in stay or d.contact_id in stay[r] for r in reasons) else OFF_DUTY

    def next(self, team, step: int, asked: set, failed: set, moment) -> Ask:
        """After ``step``, with ``asked`` who has the alert in this round, and
        ``failed`` who couldn't be reached."""
        rules, span = self.roster.rules[team.pk], self.span(team, moment)
        skipped = []

        def can(contact, at_step, reason) -> bool:
            why = rules.unreachable.get(contact) if contact in self.contacts else sc.NO_EMAIL
            if why:
                skipped.append((at_step, contact, reason, WHY_NOT[why]))
            return not why

        reason, asks = Delivery.FALLBACK, []
        if span.state == sc.OFF_HOURS:
            if team.outside_hours == team.WAIT:
                return Ask(wait=span.end)
        elif span.state == sc.GAP:
            reason = Delivery.GAP
            if span.reason in WHY_NOT and span.contact not in failed | asked:
                can(span.contact, min(step + 1, 3), Delivery.ON_CALL)
            asks = [(2, rules.standby(moment), Delivery.STANDBY)]
        elif step == 0:
            return Ask(span.contact, 1, Delivery.ON_CALL)
        else:
            standby = rules.standby(moment)
            if team.skip_second:
                second = None
            elif team.second_id:
                second = rules.here(team.second_id, moment)
            else:
                second = next((c for c in rules.order(moment)
                               if c not in (span.contact, standby) and c not in asked), None)
            # A handover since the last step: the person on call now comes first.
            asks = [(step + 1, span.contact, Delivery.ON_CALL),
                    (2, standby, Delivery.STANDBY), (3, second, Delivery.SECOND)]
        for n, who, why in asks:
            if (step < n < LAST and who is not None and who not in asked | failed
                    and can(who, n, why)):
                return Ask(who, n, why, skipped)
        # The fallback is asked also when they were before: nobody acknowledged.
        who = rules.last_resort(team.fallback_id, moment)
        if who in failed or not can(who, LAST, reason):
            who = None
        return Ask(who, LAST, reason, skipped)


class _Past:
    """Who was asked about these alerts before."""

    def __init__(self, rows):
        self.round = defaultdict(lambda: (set(), set()))
        self.got: dict = {}
        if not rows:
            return
        for d in Delivery.objects.filter(
                _about({r.subject_id for r in rows}), step__isnull=False).only(
                "alert", "problem", "team", "round", "step", "contact", "status", "error", "created_at"):
            asked, failed = self.round[d.subject_id, d.team_id, d.round]
            reached = d.status in Delivery.LIVE or d.error == ALREADY
            (asked if reached else failed).add(d.contact_id)
            if d.status in (Delivery.SENDING, Delivery.SENT):
                key = (d.subject_id, d.contact_id, d.step)
                self.got[key] = max(d.created_at, self.got.get(key, d.created_at))

    def of(self, row) -> tuple[set, set]:
        return self.round[row.subject_id, row.team_id, row.round]

    def has(self, row, ask: Ask) -> bool:
        """Whether this person got this alert at this step from another team."""
        at = self.got.get((row.subject_id, ask.contact, ask.step))
        return at is not None and at >= (row.round_at or row.subject.opened_at)


# ─── planning ────────────────────────────────────────────────────────────────

_ALERT = ("alert__target_ip__assigned_device__site", "alert__target_ip__prefix__site",
          "alert__template", "alert__watched_endpoint", "alert__root_cause", "problem__rule")


def _stopped(rows, tenant_id, now) -> dict:
    """``{row id: why}`` for the rows whose steps stand still now."""
    from monitoring.exclusion import paused_ip_ids
    from monitoring.models import Alert, RootCauseIncident
    from monitoring.notify import open_silences, silence_covers

    out = {r.pk: "taken" for r in rows if r.problem_id and _acknowledged(r.problem)}
    rows = [r for r in rows if r.alert_id]
    if not rows:
        return out
    silences = open_silences(tenant_id, now)
    if any(s.match_tag_slugs for s in silences):
        prefetch_related_objects([r.alert.target_ip for r in rows if r.alert.target_ip], TAGS)
    paused = paused_ip_ids({r.alert.target_ip_id for r in rows})
    teams = set(teams_with_mail(tenant_id).values_list("pk", flat=True))
    for r in rows:
        a = r.alert
        if a.acknowledged_at is not None:
            why = "acknowledged"
        elif a.notify_state != Alert.NOTIFY_SENT or (
                a.root_cause_id and a.root_cause.status != RootCauseIncident.RESOLVED):
            why = "explained by a root cause"
        elif a.flapping:
            why = "flapping"
        elif any(silence_covers(s, a) for s in silences):
            why = "silenced or in maintenance"
        elif a.target_ip_id in paused:
            why = "monitoring is paused"
        elif r.team_id not in teams:
            why = "the team is on no mail channel"
        else:
            continue
        out[r.pk] = why
    return out


def _drop(rows, why: dict) -> None:
    """Messages of these rows that aren't on their way yet are not needed."""
    by_why = defaultdict(Q)
    for r in rows:
        about = {"alert": r.alert_id} if r.alert_id else {"problem": r.problem_id}
        by_why[why[r.pk]] |= Q(team=r.team_id, **about)
    for text, which in by_why.items():
        Delivery.objects.filter(which, status=Delivery.QUEUED, step__isnull=False).update(
            status=Delivery.SKIPPED, error=f"Not sent: {text}.")


def _close(rows, now) -> list:
    """The alerts and problems of these rows are over: those who got one hear of
    it, unless they are off duty by now. Nobody hears of a problem that was
    taken, or from who closed it."""
    if not rows:
        return []
    _drop(rows, {r.pk: "resolved" if r.alert_id else "closed" for r in rows})
    loud, told, heard, out = _loud(rows, now), set(), {}, []
    if any(r.problem_id for r in rows):
        from problems.models import closed_by

        about = {r.problem_id for r in rows if r.problem_id}
        told |= closed_by(about)
        # It may have been closed and opened before.
        heard = {(p, c): at for p, c, at in Delivery.objects.filter(
            problem__in=about, reason=Delivery.RESOLVED).values_list(
            "problem", "contact").annotate(at=Max("created_at"))}
    got = list(Delivery.objects.filter(
        _about(loud), step__isnull=False, contact__isnull=False,
        status__in=(Delivery.SENDING, Delivery.SENT)).select_related(
        "contact", "team__tenant", "problem__rule"))
    book = Book(list({d.team_id: d.team for d in got}.values()), now)
    for d in got:
        before = heard.get((d.subject_id, d.contact_id))
        if (d.subject_id, d.contact_id) not in told and (
                before is None or d.created_at > before) and (
                not book.off_duty(d, [d.reason], now)):
            told.add((d.subject_id, d.contact_id))
            out.append(_message(d.tenant_id, d.team, {d.contact_id: d.contact}, d.contact_id,
                                Delivery.RESOLVED, alert_id=d.alert_id, problem_id=d.problem_id,
                                created_at=now))
    for r in rows:
        r.state, r.next_at = r.OVER, None
    return out


def _loud(rows, now) -> set:
    """The ids of what is over and was still open for the people who got it."""
    from monitoring.notify import open_silences, silence_covers

    alerts = [r.alert for r in rows if r.alert_id]
    silences = open_silences(rows[0].tenant_id, now) if alerts else []
    return {a.pk for a in alerts if not a.flapping
            and not any(silence_covers(s, a) for s in silences)} | {
        r.problem_id for r in rows if r.problem_id and not _acknowledged(r.problem)
        and r.problem.status != r.problem.DUPLICATE}


def _plan(tenant_id, now) -> None:
    """Look at every open alert and problem of the tenant that has steps: stop,
    start again, take the next step, or close. The number of queries doesn't
    depend on how many there are."""
    with _locked(tenant_id):
        rows = list(OnCallAlert.objects.filter(tenant_id=tenant_id).exclude(
            state=OnCallAlert.OVER).select_related("team__tenant", *_ALERT))
        if not rows:
            return
        over = [r for r in rows if _over(r.subject)]
        firing = [r for r in rows if not _over(r.subject)]
        messages, changed = _close(over, now), list(over)
        why = _stopped(firing, tenant_id, now)
        stop = [r for r in firing if r.pk in why and r.state != r.STOPPED]
        if stop:
            _drop(stop, why)
        for r in stop:
            r.state, r.next_at = r.STOPPED, None
        again = _new_turn([r for r in firing if r.pk not in why], now)
        due = []
        for r in firing:
            if r.pk in why:
                continue
            if r in again:
                _drop([r], {r.pk: "asked again"})
                _again(r, now, now)
            if r.state == r.STOPPED:
                _again(r, now, now)
            if r.state == r.WAITING and r.next_at is not None and r.next_at <= now:
                due.append(r)
        if due:
            messages += _ask(due, tenant_id, now)
        OnCallAlert.objects.bulk_update(
            changed + stop + due, ["state", "step", "round", "round_at", "next_at"],
            batch_size=500)
        Delivery.objects.bulk_create(messages, batch_size=500)


def _new_turn(rows, now) -> list:
    """The rows whose steps start again because somebody else is on call by now:
    once for each, and only when the alert opened in the turn before this one.
    An alert that nobody takes doesn't come back at every handover."""
    rows = [r for r in rows if r.alert_id and not r.handed_over and r.step
            and r.state in (r.WAITING, r.DONE)]
    if not rows:
        return []
    since = max(min(r.alert.opened_at for r in rows), now - sc.LOOK)
    book, spans = roster.spans(
        list({r.team_id: r.team for r in rows}.values()), since, now + DELAYED, now)
    found, over = [], []
    for r in rows:
        # Who had it since it opened. Closed hours and gaps count only when it
        # opened in one.
        opened, turns = r.alert.opened_at, []
        for s in spans[r.team_id]:
            if s.end <= opened or s.start > now:
                continue
            who = s.contact if s.state == sc.ON else None
            if who is None and (s.start > opened or (
                    s.state == sc.OFF_HOURS and r.team.outside_hours == r.team.WAIT)):
                continue
            if not turns or turns[-1][0] != who:
                turns.append((who, s.start))
        if len(turns) == 2 and book.rules[r.team_id].spans(now, now + DELAYED)[0].state == sc.ON:
            found.append((r, *turns[1]))
        elif len(turns) > 2 or opened < since:
            over.append(r.pk)
    if found:
        # Asked since the turn began, as when a silence ended.
        got = {(d.alert_id, d.team_id, d.contact_id): d.created_at for d in Delivery.objects.filter(
            alert__in={r.alert_id for r, _, _ in found}, step__isnull=False,
            status__in=Delivery.LIVE).order_by("created_at")}
        over += [r.pk for r, _, _ in found]
        found = [r for r, who, start in found
                 if (at := got.get((r.alert_id, r.team_id, who))) is None or at < start]
    OnCallAlert.objects.filter(pk__in=over).update(handed_over=True)
    return found


def _again(row, now, when) -> None:
    """Back to step 1. A new round only when somebody could have been asked."""
    row.state, row.next_at = row.WAITING, when
    row.step, row.round, row.round_at = 0, row.round + 1, now


def _ask(due, tenant_id, now) -> list:
    book = Book(list({r.team_id: r.team for r in due}.values()), now)
    past, out = _Past(due), []
    for r in due:
        ask = book.ask(r, past, now)
        about = {"alert_id": r.alert_id, "problem_id": r.problem_id, "round": r.round,
                 "created_at": now}
        for step, contact, reason, text in ask.skipped:
            out.append(_message(tenant_id, r.team, book.contacts, contact, reason, step=step,
                                status=Delivery.SKIPPED, error=text, **about))
        if ask.wait is not None:
            if r.step:
                _again(r, now, ask.wait)
            r.next_at = ask.wait
            continue
        r.step = ask.step
        r.state = r.DONE if ask.step == LAST else r.WAITING
        r.next_at = None if ask.step == LAST else now + dt.timedelta(minutes=r.team.step_minutes)
        if ask.contact is None:
            if not past.of(r)[0]:
                log.warning("%s %s: nobody of team %s was reached",
                            "alert" if r.alert_id else "problem", r.subject_id, r.team_id)
                _again(r, now, now + NOBODY)
            continue
        out.append(_message(
            tenant_id, r.team, book.contacts, ask.contact, ask.reason, step=ask.step,
            **({"status": Delivery.SKIPPED, "error": ALREADY} if past.has(r, ask) else {}),
            **about))
    return out


# ─── what the alert engine calls ─────────────────────────────────────────────

@contextmanager
def told_already():
    """Around messages about alerts that were given to :func:`begin` before."""
    token = _told_already.set(True)
    try:
        yield
    finally:
        _told_already.reset(token)


def begin(tenant_id, alerts, now=None) -> None:
    """Start the steps of ``alerts`` in every team whose channel takes them. An
    alert that has steps keeps them."""
    if _told_already.get():
        return
    channels = _channels(tenant_id) if alerts else []
    if channels and _open_tenant(tenant_id):
        _begin(tenant_id, alerts, channels, now or timezone.now())
    settle(tenant_id, now)


def _begin(tenant_id, alerts, channels, now) -> None:
    from monitoring.channel_filters import ids_of, share_places
    from monitoring.notify import _scope_allows, _wants

    prefetch_related_objects(alerts, "target_ip__assigned_device__site",
                             "target_ip__prefix__site", "watched_endpoint", "template")
    share_places(channels, {a.target_ip_id for a in alerts})
    pairs = {
        (a.pk, team) for a in alerts for c in channels
        if _wants(c, a.check_status, a.severity)
        and _scope_allows(c, a.address, a.target_ip_id)
        for team in ids_of(c, "team_ids")}
    OnCallAlert.objects.bulk_create(
        [OnCallAlert(tenant_id=tenant_id, alert_id=a, team_id=t, next_at=now) for a, t in pairs],
        ignore_conflicts=True, batch_size=500)


def begin_problem(problem, now=None, at=None) -> None:
    """Start the steps of a problem in its team, or start them again, ``at`` a
    moment or now. Inside the transaction that changes the problem; the caller
    sees to :func:`run`."""
    now = now or timezone.now()
    at = at or now
    with _locked(problem.tenant_id):
        row, made = OnCallAlert.objects.get_or_create(
            problem=problem, team=problem.team,
            # A mail from before, from the team that had it, doesn't count.
            defaults={"tenant_id": problem.tenant_id, "next_at": at, "round_at": now})
        if not made:
            _drop([row], {row.pk: "asked again"})
            _again(row, now, at)
            row.save(update_fields=["state", "step", "round", "round_at", "next_at"])


def ask_now(team, contact_id, now) -> None:
    """The person on call said they can't be. What nobody has acknowledged goes to
    ``contact_id``, who gets the alerts now, without waiting for the next step.
    Not again when they were asked already."""
    with _locked(team.tenant_id):
        rows = list(OnCallAlert.objects.filter(
            team=team, state=OnCallAlert.WAITING, step__gt=0, next_at__gt=now))
        past = _Past(rows)
        rows = [r for r in rows if not any(contact_id in who for who in past.of(r))]
        for r in rows:
            r.next_at = now
        OnCallAlert.objects.bulk_update(rows, ["next_at"], batch_size=500)


def last_asked(problem):
    """When somebody of its team was asked last."""
    return Delivery.objects.filter(
        problem=problem, team=problem.team_id, step__isnull=False,
        status__in=Delivery.LIVE).aggregate(at=Max("created_at"))["at"]


def all_asked(problem, before) -> bool:
    """Whether its team has no step left, and was asked last before ``before``."""
    row = OnCallAlert.objects.filter(problem=problem, team=problem.team_id).first()
    if row is None or row.state in (row.WAITING, row.STOPPED):
        return row is None
    at = last_asked(problem)
    return at is None or at < before


def end_problem(problem) -> None:
    """Its team doesn't have it any more. Nobody hears of that from here."""
    with _locked(problem.tenant_id):
        rows = list(OnCallAlert.objects.filter(problem=problem).exclude(state=OnCallAlert.OVER))
        _drop(rows, {r.pk: "with another team" for r in rows})
        OnCallAlert.objects.filter(pk__in=[r.pk for r in rows]).update(
            state=OnCallAlert.OVER, next_at=None)


def settle(tenant_id, now=None) -> None:
    """Look at the tenant's alerts now instead of within a minute, and send what
    is decided once the caller's transaction is through."""
    if _told_already.get() or not OnCallAlert.objects.filter(tenant_id=tenant_id).exclude(
            state=OnCallAlert.OVER).exists():
        return
    if not _open_tenant(tenant_id) or not mail_on(tenant_id):
        return
    _plan(tenant_id, now or timezone.now())
    _deliver_after(tenant_id)


def _deliver_after(tenant_id) -> None:
    def go():
        try:
            deliver(tenant_id)
        except Exception:  # noqa: BLE001 - the job of the next minute tries again
            log.exception("on-call mails of tenant %s failed", tenant_id)

    transaction.on_commit(go)


def told(alerts=(), incident=None) -> set:
    """The addresses, in lower case, that get all of ``alerts`` (or the message
    about ``incident``) from here just now."""
    since = timezone.now() - FRESH
    rows = Delivery.objects.filter(status__in=Delivery.LIVE, created_at__gte=since)
    if incident is not None:
        rows = rows.filter(incident=incident)
        return {a.lower() for a in rows.values_list("address", flat=True)}
    wanted, got = {a.pk for a in alerts}, defaultdict(set)
    for address, alert in rows.filter(alert__in=wanted).values_list("address", "alert"):
        got[address.lower()].add(alert)
    return {address for address, has in got.items() if has >= wanted}


def reached_now(teams, now=None) -> list:
    """The contacts a message to these teams reaches now."""
    now = now or timezone.now()
    book, out = Book(teams, now), {}
    for team in teams:
        who = who_now(team, book.roster.rules[team.pk], book.span(team, now), now)
        contact = who and book.roster.contacts.get(who[0])
        if contact and roster.unreachable(contact) is None:
            out[contact.pk] = contact
    return list(out.values())


def root_cause(incident, event: str, team_ids) -> None:
    """The message about a root cause: to whoever is on call, and at the end to
    those who got the first one. The steps are those of the root's own alert."""
    tenant_id, now = incident.tenant_id, timezone.now()
    if not _open_tenant(tenant_id) or not mail_on(tenant_id):
        return
    messages = []
    if event == "resolved":
        seen = set()
        got = list(Delivery.objects.filter(
            incident=incident, reason=Delivery.ROOT_CAUSE, contact__isnull=False,
            status__in=Delivery.LIVE).select_related("contact", "team__tenant"))
        book = Book(list({d.team_id: d.team for d in got}.values()), now)
        for d in got:
            if d.contact_id not in seen and not book.off_duty(d, [d.reason], now):
                seen.add(d.contact_id)
                messages.append(_message(tenant_id, d.team, {d.contact_id: d.contact},
                                         d.contact_id, Delivery.RESOLVED, incident=incident))
    else:
        teams = list(OnCallTeam.objects.filter(
            tenant_id=tenant_id, pk__in=team_ids).select_related("tenant"))
        book = Book(teams, now)
        for team in teams:
            who = who_now(team, book.roster.rules[team.pk], book.span(team, now), now)
            if who is None:
                continue
            why = book.roster.rules[team.pk].unreachable.get(who[0])
            messages.append(_message(
                tenant_id, team, book.contacts, who[0], Delivery.ROOT_CAUSE, incident=incident,
                **({"status": Delivery.SKIPPED, "error": WHY_NOT[why]} if why else {})))
    Delivery.objects.bulk_create(messages)
    _deliver_after(tenant_id)


# ─── sending ─────────────────────────────────────────────────────────────────

@dataclass
class Mail:
    contact: object
    rows: list
    token: str
    link_hash: str
    #: Filled in by :func:`oncall.mail.prepare`.
    next_minutes: int | None = None
    #: The messages that nobody had before: ``{id: why}``.
    first: dict = field(default_factory=dict)
    #: ``{(team id, reason): {"start", "end", "next", "waiting"}}``
    turns: dict = field(default_factory=dict)


def _advance(messages, now, *, sent: bool) -> None:
    """The clock of a step runs from the moment its mail was sent. When it
    can't be sent, the next step is due at once. After the last one the steps
    start again later, unless somebody got the alert."""
    steps = {(d.subject_id, d.team_id, d.round, d.step) for d in messages if d.step}
    if not steps:
        return
    rows = [r for r in OnCallAlert.objects.filter(
                _about({s[0] for s in steps}), team__in={s[1] for s in steps},
                state__in=[OnCallAlert.WAITING] if sent else [OnCallAlert.WAITING, OnCallAlert.DONE],
            ).select_related("team")
            if (r.subject_id, r.team_id, r.round, r.step) in steps]
    past = _Past([r for r in rows if r.state == r.DONE])
    for r in rows:
        if r.state == r.WAITING:
            r.next_at = now + dt.timedelta(minutes=r.team.step_minutes) if sent else now
        elif not past.of(r)[0]:
            _again(r, now, now + NOBODY)
    OnCallAlert.objects.bulk_update(
        rows, ["state", "step", "round", "round_at", "next_at"], batch_size=500)


def _give_up(messages, now, status, text) -> None:
    Delivery.objects.filter(pk__in=[d.pk for d in messages]).update(
        status=status, error=text[:300])
    _advance(messages, now, sent=False)


def _recover(tenant_id, now) -> bool:
    """Take back what a process that died had claimed. True when a step is due
    because of it."""
    with _locked(tenant_id):
        left = list(Delivery.objects.filter(
            tenant_id=tenant_id, status=Delivery.SENDING, claimed_at__lt=now - LEASE))
        if not left:
            return False
        log.warning("on-call: %d message(s) of tenant %s were left while sending",
                    len(left), tenant_id)
        lost = [d for d in left if d.tries >= MAX_TRIES or d.reason == Delivery.TEST]
        Delivery.objects.filter(pk__in=[d.pk for d in left if d not in lost]).update(
            status=Delivery.QUEUED,
            error="Danbyte stopped while it sent this. It is sent again.")
        _give_up(lost, now, Delivery.FAILED, "Danbyte stopped while it sent this.")
        return bool(lost)


def _outdated(tenant_id, now) -> bool:
    """Take out what waited so long, as while the mail server was away, that it
    would go to somebody off duty by now. The steps of such an alert start again
    with who is on call now, unless they have it. True when something was taken
    out: that can't be sent any more, so this comes to an end."""
    waiting = list(Delivery.objects.filter(
        Q(step__isnull=False) | Q(reason=Delivery.RESOLVED), tenant_id=tenant_id,
        status=Delivery.QUEUED, contact__isnull=False, created_at__lte=now - DELAYED,
    ).select_related("team__tenant", "alert", "problem__rule"))
    if not waiting:
        return False
    book = Book(list({d.team_id: d.team for d in waiting}.values()), now)
    ends = [d for d in waiting if not d.step]
    asked = defaultdict(set)
    if ends:
        for d in Delivery.objects.filter(
                _about({d.subject_id for d in ends} - {None})
                | Q(incident__in={d.incident_id for d in ends} - {None}),
                Q(step__isnull=False) | Q(reason=Delivery.ROOT_CAUSE),
                contact__in={d.contact_id for d in ends},
                status__in=(Delivery.SENDING, Delivery.SENT)):
            asked[d.subject_id, d.incident_id, d.team_id, d.contact_id].add(d.reason)
    out = defaultdict(list)
    for d in ends:
        reasons = asked[d.subject_id, d.incident_id, d.team_id, d.contact_id]
        if reasons and (why := book.off_duty(d, reasons, now)):
            out[why].append(d.pk)
    stale = defaultdict(list)
    for d in waiting:
        if d.step and not _acknowledged(d.subject) and not _over(d.subject) and (
                why := book.off_duty(d, [d.reason], now)):
            out[why].append(d.pk)
            stale[d.subject_id, d.team_id].append(d)
    for why, ids in out.items():
        Delivery.objects.filter(pk__in=ids).update(
            status=Delivery.SKIPPED, error=f"Not sent: {why}.")
    if stale:
        rows = [r for r in OnCallAlert.objects.filter(
                    _about({s for s, _ in stale}), team__in={t for _, t in stale},
                    state__in=[OnCallAlert.WAITING, OnCallAlert.DONE],
                ).select_related("team") if (r.subject_id, r.team_id) in stale]
        has = {(d.subject_id, d.team_id, d.round, d.contact_id) for d in Delivery.objects.filter(
            _about({r.subject_id for r in rows}), step__isnull=False,
            status__in=(Delivery.SENDING, Delivery.SENT))}
        for r in rows:
            span = book.span(r.team, now)
            if span.state == sc.ON and (r.subject_id, r.team_id, r.round, span.contact) in has:
                # They have it. The step after the one taken out comes now.
                if r.state == r.WAITING and r.step in {d.step for d in stale[r.subject_id, r.team_id]}:
                    r.next_at = now
                continue
            _drop([r], {r.pk: "asked again"})
            _again(r, now, now)
        OnCallAlert.objects.bulk_update(
            rows, ["state", "step", "round", "round_at", "next_at"], batch_size=500)
    return bool(out)


def _claim(tenant_id, now) -> Mail | bool | None:
    """All that waits for the person who waits longest, as one mail. None:
    nothing to send now. True: something was given up, look again."""
    from . import handover
    from .links import make_token

    # Durable: the claim is in the database before the mail goes out.
    with transaction.atomic(durable=True), _locked(tenant_id):
        if _outdated(tenant_id, now):
            return True
        waiting = Delivery.objects.filter(tenant_id=tenant_id, status=Delivery.QUEUED)
        busy = Delivery.objects.filter(
            tenant_id=tenant_id, contact__isnull=False, claimed_at__gt=now - SPACING,
        ).exclude(reason=Delivery.TEST)
        # A mail about a problem never holds up one about an alert.
        about_problem = Q(problem__isnull=False)
        first = waiting.exclude(
            reason=Delivery.RESOLVED, problem__isnull=True,
            created_at__gt=now - RESOLVED_WAIT).exclude(
            contact__in=busy.exclude(about_problem).values("contact")).exclude(
            about_problem, contact__in=busy.values("contact")).order_by(
            ExpressionWrapper(about_problem, output_field=BooleanField()),
            "created_at", "pk").first()
        if first is None:
            return None
        if first.contact_id is None:
            _give_up([first], now, Delivery.SKIPPED, "The contact was deleted.")
            return True
        rows = list(waiting.filter(contact=first.contact_id).select_related(
            "team__tenant", "contact__user", "incident__device__site", "problem__site",
            "hand_over__asker", "hand_over__contact", "hand_over__absence",
            *_ALERT).order_by("created_at", "pk"))
        contact = rows[0].contact
        why = roster.unreachable(contact)
        if why:
            _give_up(rows, now, Delivery.SKIPPED, WHY_NOT[why])
            return True
        # Acknowledged or resolved while other mails were sent.
        late = [d for d in rows if d.step
                and (_acknowledged(d.subject) or _over(d.subject))]
        if late:
            Delivery.objects.filter(pk__in=[d.pk for d in late]).update(
                status=Delivery.SKIPPED, error="Not sent: acknowledged or resolved.")
            rows = [d for d in rows if d not in late]
            if not rows:
                return True
        # The mail server was away for so long.
        begun = [d for d in rows if d.reason == Delivery.BEFORE and d.turn_at <= now]
        if begun:
            Delivery.objects.filter(pk__in=[d.pk for d in begun]).update(
                status=Delivery.SKIPPED, error="Not sent: the turn has begun.")
            rows = [d for d in rows if d not in begun]
            if not rows:
                return True
        rows = handover.still_worth(rows)
        if not rows:
            return True
        token, link_hash = make_token()
        for d in rows:
            d.status, d.claimed_at, d.link_hash = Delivery.SENDING, now, link_hash
            d.address, d.tries = contact.email, d.tries + 1
        Delivery.objects.bulk_update(
            rows, ["status", "claimed_at", "link_hash", "address", "tries"], batch_size=500)
    return Mail(contact, rows, token, link_hash)


FOR_GOOD, THIS_MAIL, THE_SERVER = "for_good", "this_mail", "the_server"


def failure(exc: Exception) -> str:
    """What went wrong: this address or mail for good, this mail for now, or the
    way to the mail server, which is the same for everybody."""
    import smtplib

    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = [answer[0] for answer in exc.recipients.values()]
        return FOR_GOOD if codes and min(codes) >= 500 else THIS_MAIL
    if isinstance(exc, smtplib.SMTPDataError):
        return FOR_GOOD if exc.smtp_code >= 500 else THIS_MAIL
    # The server can't take this address. What else it doesn't support, such as
    # STARTTLS or a login, is the same for everybody.
    if isinstance(exc, UnicodeError) or (
            isinstance(exc, smtplib.SMTPNotSupportedError) and "SMTPUTF8" in str(exc)):
        return FOR_GOOD
    # The guard on addresses of mail servers raises a ValueError of its own.
    from core.ssrf import SSRFError

    return THE_SERVER if isinstance(exc, (OSError, SSRFError)) else THIS_MAIL


def error_text(exc: Exception) -> str:
    from core.email import smtp_error_text

    return smtp_error_text(exc)[:300] or "The mail could not be sent. See the server log."


def deliver(tenant_id, now=None) -> int:
    """Send what is queued, one mail per person. Returns how many went out."""
    if not _open_tenant(tenant_id) or not mail_on(tenant_id):
        return 0
    from .mail import compose, prepare, send

    sent, fixed = 0, now
    while True:
        now = fixed or timezone.now()
        mail = _claim(tenant_id, now)
        if mail is None:
            return sent
        if mail is True:
            _plan(tenant_id, now)
            continue
        mine = Delivery.objects.filter(link_hash=mail.link_hash, status=Delivery.SENDING)
        try:
            prepare(mail)
            send(compose(mail), mail.contact)
        except Exception as exc:  # noqa: BLE001 - every failure is written down
            kind, text = failure(exc), error_text(exc)
            log.warning("on-call mail to contact %s failed (%s): %s", mail.contact.pk, kind, text,
                        exc_info=kind == THIS_MAIL)
            with _locked(tenant_id):
                over = [d for d in mail.rows
                        if kind == FOR_GOOD or kind == THIS_MAIL and d.tries >= MAX_TRIES]
                # Unless the lease ran out and another process has it by now.
                if mine.exclude(pk__in=[d.pk for d in over]).update(
                        status=Delivery.QUEUED, error=text) + mine.count():
                    _give_up(over, now, Delivery.FAILED, text)
            if over:
                _plan(tenant_id, now)
            if kind == THE_SERVER:
                # Not the fault of this mail, and the next person's won't go either.
                Delivery.objects.filter(pk__in=[d.pk for d in mail.rows], tries__gt=0).update(
                    tries=F("tries") - 1)
                return sent
            continue
        done = fixed or timezone.now()
        with _locked(tenant_id):
            if mine.update(status=Delivery.SENT, sent_at=done, error=""):
                _advance(mail.rows, done, sent=True)
        sent += 1


# ─── mails about turns ───────────────────────────────────────────────────────

@dataclass
class Turn:
    """One person on call for a team until it is somebody else, over the hours
    the team doesn't work. ``contact`` is None when nobody is on call."""

    contact: object
    start: dt.datetime
    end: dt.datetime
    rotation: str = ""
    #: What it is a turn of: a rotation, or a shift planned beside them.
    line: object = ""
    #: The person was on call until it began, or is from its end on.
    goes_on_from: bool = False
    goes_on: bool = False


def turns_in(spans) -> list[Turn]:
    """The turns in order of their start. With several rotations each has its
    own: a week of days is one turn, whoever has the nights."""
    spans = [s for s in spans if s.state != sc.OFF_HOURS]
    several = any(s.rotation for s in spans)
    out: list[Turn] = []
    last: dict = {}
    before = None
    for s in spans:
        who = s.contact if s.state == sc.ON else None
        line = (s.shift or s.rotation) if several else ""
        turn = last.get(line)
        if turn is None or turn.contact != who:
            turn = last[line] = Turn(who, s.start, s.end, s.rotation, line)
            turn.goes_on_from = before is not None and before.contact == who
            out.append(turn)
        if before is not None:
            before.goes_on = before.contact == who
        turn.end, turn.goes_on = s.end, False
        before = turn
    return out


def _due(team, turns, hours, now, on_call=None, holiday=lambda day: None) -> list[tuple]:
    """``[(reason, turn, turn_at)]``: the mails about turns that are due.
    ``hours(contact)`` are the working hours that count, None for a contact that
    is gone. ``on_call`` is who is on call now."""
    first = min((t.start for t in turns), default=now)

    def fresh(turn, moment) -> bool:
        """Since the moment, or since the person was at work after it."""
        if team.workday_mails:
            moment = workday.at_work(hours(turn.contact), moment, holiday)
        return moment <= now < moment + TURN_WINDOW

    out = []
    for turn in turns:
        if turn.contact is None or hours(turn.contact) is None:
            continue
        if turn.start > now:
            if not team.before_mail or turn.start <= now + TOO_SHORT:
                continue
            if team.workday_mails:
                own = hours(turn.contact)
                at = workday.day_before(own, turn.start, holiday)
                due = at is not None and at <= now and workday.at_work(own, now, holiday) == now
            else:
                due = turn.start <= now + sc.DAY
            if due:
                out.append((Delivery.BEFORE, turn, turn.start))
        # At this very moment: not written down yet, so the next minute.
        elif turn.start < now < turn.end:
            # The first may have begun long before.
            if team.handover_mail and turn.start > first and not turn.goes_on_from and (
                    fresh(turn, turn.start)):
                out.append((Delivery.HANDOVER, turn, turn.start))
        elif turn.end < now and team.end_mail and not turn.goes_on and (
                turn.contact != on_call and fresh(turn, turn.end)):
            out.append((Delivery.ENDED, turn, turn.end))
    return out


def _turn_mails(tenant_id, now) -> None:
    """Queue the mails about turns: the day before, when one begins and when it
    is over. What was, comes from the turns that were written down
    (:mod:`oncall.turns`), what comes from the plan as it is now."""
    from . import handover

    with _locked(tenant_id):
        teams = list(teams_with_mail(tenant_id).filter(MAILS_TURNS).select_related(
            "tenant", "holiday_calendar"))
        if not teams:
            return
        book, spans = roster.spans(teams, now - TURN_LOOK, now + TURN_LOOK, now)
        done = defaultdict(list)
        for d in Delivery.objects.filter(
                team__in=teams, reason__in=[*ABOUT_TURNS, Delivery.CHANGED], created_at__gte=now - TURN_LOOK):
            done[d.team_id, d.contact_id, d.reason].append(d)
        heard = handover.heard_of(teams, now - TURN_LOOK)
        messages = []
        for team in teams:
            def hours(contact, zone=book.zones[team.pk]):
                found = book.contacts.get(contact)
                return found and workday.hours_of(found, zone)

            on_call = next((s.contact for s in spans[team.pk]
                            if s.state == sc.ON and s.start <= now < s.end), None)
            for reason, turn, at in _due(team, turns_in(spans[team.pk]), hours, now, on_call,
                                         workday.holidays(team.holiday_calendar)):
                if any(d.turn_at == at if reason == Delivery.BEFORE else d.created_at >= at
                       for d in done[team.pk, turn.contact, reason]):
                    continue
                # Told when somebody took over, or gave it back.
                if reason != Delivery.BEFORE and any(
                        d.created_at >= at for d in done[team.pk, turn.contact, Delivery.CHANGED]):
                    continue
                # So did a hand-over. The day before, that may be long ago.
                since = at - sc.DAY if reason == Delivery.BEFORE else at
                if any(w >= since for w in heard.get((team.pk, turn.contact, at), ())):
                    continue
                messages.append(_message(tenant_id, team, book.contacts, turn.contact, reason,
                                         turn_at=at, created_at=now))
        Delivery.objects.bulk_create(messages)


# ─── every minute ────────────────────────────────────────────────────────────

def run(tenant_id, now=None) -> int:
    """Everything that is due for one tenant. Returns how many mails went out."""
    from . import stepaway

    if not _open_tenant(tenant_id) or not mail_on(tenant_id):
        return 0
    when = now or timezone.now()
    _recover(tenant_id, when)
    _turn_mails(tenant_id, when)
    stepaway.tell_others(tenant_id, when)
    _plan(tenant_id, when)
    return deliver(tenant_id, now)


def run_all(now=None) -> dict:
    from monitoring.models import NotificationChannel

    from . import stepaway

    tenants = set(OnCallAlert.objects.exclude(state=OnCallAlert.OVER).values_list(
        "tenant_id", flat=True).distinct())
    tenants |= set(Delivery.objects.filter(
        status__in=[Delivery.QUEUED, Delivery.SENDING]).values_list("tenant_id", flat=True))
    tenants |= set(NotificationChannel.objects.filter(
        enabled=True, kind="email", oncall_teams__in=OnCallTeam.objects.filter(MAILS_TURNS),
    ).values_list("tenant_id", flat=True))
    tenants |= set(stepaway.recent(now or timezone.now()).values_list("tenant_id", flat=True))
    out = {"mails": 0, "failed": 0}
    for tenant_id in tenants:
        try:
            out["mails"] += run(tenant_id, now)
        except Exception:  # noqa: BLE001 - one tenant must not stop the others
            log.exception("on-call steps of tenant %s", tenant_id)
            out["failed"] += 1
    return out


# ─── for the pages ───────────────────────────────────────────────────────────

_RANK = {OnCallAlert.WAITING: 0, OnCallAlert.STOPPED: 1, OnCallAlert.DONE: 2}


def outlook(alerts, teams, now=None) -> dict:
    """``{alert id: {state, next_at, next_contact}}`` for the firing alerts with
    steps in one of ``teams`` (a queryset). A few queries for any number."""
    return _outlook([a for a in alerts if not _over(a)], "alert", teams, now)


def outlook_problems(problems, teams, now=None) -> dict:
    """The same for open problems."""
    return _outlook([p for p in problems if p.is_open], "problem", teams, now)


def _outlook(subjects, name: str, teams, now) -> dict:
    firing = {s.pk: s for s in subjects}
    rows = list(OnCallAlert.objects.filter(**{f"{name}__in": firing}, team__in=teams).exclude(
        state=OnCallAlert.OVER).select_related(
        "team__tenant", *(["problem__rule"] if name == "problem" else ["alert"]))) if firing else []
    if not rows:
        return {}
    now = now or timezone.now()
    first: dict = {}
    for r in sorted(rows, key=lambda r: (_RANK[r.state], r.next_at or now)):
        first.setdefault(r.subject_id, r)
    waiting = [r for r in first.values()
               if r.state == r.WAITING and not _acknowledged(firing[r.subject_id])]
    book = Book(list({r.team_id: r.team for r in waiting}.values()), now)
    past = _Past(waiting)
    out = {}
    for pk, r in first.items():
        said = {"state": r.state, "next_at": None, "next_contact": None}
        if _acknowledged(firing[pk]):
            said["state"] = "acknowledged"
        elif r.state == r.WAITING and r.next_at is not None:
            moment = min(max(r.next_at, now), now + AHEAD)
            who = book.contacts.get(book.ask(r, past, moment).contact)
            said |= {"next_at": r.next_at,
                     "next_contact": who and {
                         "id": str(who.pk), "name": who.name, "avatar": avatar_for(who.user)}}
        out[pk] = said
    return out
