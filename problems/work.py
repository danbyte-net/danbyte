"""Everything that happens to a problem. The one place that changes them.

Who may do it is the caller's to check. Each change locks the problem, looks at
it again, writes its event, and hands the mails to a job once it is saved.
"""
from __future__ import annotations

import datetime as dt

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from api.models import NumIdSequence
from auth_api.people_scope import full_name

from . import parts, tell, when
from .models import EVERYBODY, RANK, Problem, ProblemEvent, ProblemReport

E = ProblemEvent

PER_HOUR = 20
#: A new report on a problem nobody took asks the team again after this.
ASK_AGAIN = dt.timedelta(hours=4)
#: How often one reporter's reopening may ask the team about one problem.
REOPEN_ASKS = dt.timedelta(hours=1)
REOPEN_WITHIN = dt.timedelta(days=7)


class Refused(Exception):
    """Said to the person as it is."""


class TooMany(Refused):
    pass


# ─── small parts ─────────────────────────────────────────────────────────────

class Actor:
    """Who does something: an account, a contact with a link from a mail, or
    somebody in another system, of whom there is only a ``name``."""

    def __init__(self, user=None, contact=None, name=""):
        self.contact = contact
        self.user = user or (contact.user if contact is not None else None)
        self.name = (full_name(user) if user is not None
                     else contact.name if contact is not None else name)


def _event(problem, kind, *, actor=None, report=None, text="", reporter=False) -> ProblemEvent:
    """``reporter``: done by who reported it. Their name stands on the report
    only, so it goes with their account."""
    return E.objects.create(
        problem=problem, kind=kind, report=report, text=text,
        actor=actor and actor.user, actor_name="" if reporter or actor is None else actor.name)


def _lock(problem) -> Problem:
    """The row as it is now, nobody else's until the transaction ends."""
    return Problem.objects.select_for_update(of=("self",), no_key=True).select_related(
        "tenant", "team__tenant", "rule").get(pk=problem.pk)


def _lock_open(problem) -> Problem:
    problem = _lock(problem)
    if not problem.is_open:
        raise Refused("This problem is closed.")
    return problem


def _untake(problem) -> None:
    problem.status, problem.taken_at = Problem.NEW, None
    problem.taken_by = problem.taken_by_contact = None
    problem.taken_by_name = ""


def _ask(problem, now, after=None) -> None:
    """The on-call steps start, now or when the hours begin. Not before
    ``after``."""
    from oncall import steps

    at = max(now, after or now)
    problem.looked_at = when.looked_at(problem.rule, problem.team, problem.affected, at)
    steps.begin_problem(problem, now, at)


def _move(problem, team, now, actor=None) -> None:
    """To another team, which is asked from step 1. The caller saves."""
    from oncall import steps

    _event(problem, E.HANDED_OVER, actor=actor, text=f"{problem.team_name} to {team.name}")
    steps.end_problem(problem)
    _untake(problem)
    problem.team, problem.team_name = team, team.name
    problem.reports.update(team_name=team.name)
    _ask(problem, now)


def _wake(problem, rule, now, *, asked: bool) -> None:
    """A new report on a problem that nobody took. When its team can't be
    reached any more it goes to the team of the rule that counts now; when all
    of the team were asked and it is a while ago, they are asked again."""
    from oncall import steps

    if problem.status != Problem.NEW:
        return
    if not when.reaches_somebody(problem.tenant, problem.team):
        if rule is None or rule.team_id == problem.team_id:
            return
        problem.rule = rule
        _move(problem, rule.team, now)
    elif asked or not steps.all_asked(problem, now - ASK_AGAIN):
        return
    else:
        _ask(problem, now)
    problem.save()


def _soon(problem) -> None:
    """Whatever follows for the people on call, once this is saved."""
    tell.after_commit(tell.run_steps, str(problem.tenant_id), queue="high")


# ─── reporting ───────────────────────────────────────────────────────────────

def check_limit(user, now=None) -> None:
    since = (now or timezone.now()) - dt.timedelta(hours=1)
    reopened = E.objects.filter(
        kind=E.REOPENED, report__reporter=user, created_at__gt=since).count()
    if reopened + ProblemReport.objects.filter(
            reporter=user, created_at__gt=since).count() >= PER_HOUR:
        raise TooMany(f"At most {PER_HOUR} reports an hour. Try again later, or call the team.")


def _candidates(tenant, kind, obj) -> list:
    """The open problems of an object, newest first."""
    ids = ProblemReport.objects.filter(
        tenant=tenant, object_type=kind.slug, object_id=obj.pk).values("problem")
    return list(Problem.objects.filter(
        pk__in=ids, status__in=Problem.OPEN).order_by("-created_at", "-number"))


def report(request, tenant, kind, obj, rule, *, text, affected, since=None, other=False):
    """A user reports ``obj``. ``(report, joined)``: joined when it went to an
    open problem this person may know of."""
    from .known import open_problems

    with transaction.atomic():
        with connection.cursor() as cur:
            # Two people at the same moment give one problem.
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 246))", [str(obj.pk)])
        known, problem = set(), None
        if not other:
            rows = _candidates(tenant, kind, obj)
            known = {k.problem.pk for k in open_problems(
                request, tenant, kind.slug, [obj.pk]).get(obj.pk, []) if k.full}
            for row in sorted(rows, key=lambda p: p.pk not in known):
                row = _lock(row)
                if row.is_open:
                    problem = row
                    break
        said = {"text": text, "affected": affected, "since": since}
        if problem is not None:
            joined = problem.pk in known
            return _join(request.user, problem, kind, obj, rule, joined, **said), joined
        return _new(request.user, tenant, kind, obj, rule, **said), False


def join(user, problem, *, text="", affected) -> ProblemReport:
    """"I have this too", about the object of the problem."""
    from .kinds import KINDS

    kind = KINDS[problem.object_type]
    with transaction.atomic():
        problem = _lock_open(problem)
        if problem.reports.filter(reporter=user, works_at__isnull=True).exists():
            raise Refused("You already reported this.")
        obj = kind.of_tenant(problem.tenant).filter(pk=problem.object_id).first()
        rule = obj and when.rule_that_answers(problem.tenant, kind, obj)
        return _join(user, problem, kind, obj, rule, True, text=text, affected=affected, since=None)


def _made(user, tenant, problem, number, kind, obj, now, **said) -> ProblemReport:
    return ProblemReport.objects.create(
        tenant=tenant, problem=problem, number=number, reporter=user, created_at=now,
        reporter_name=full_name(user), reporter_email=user.email or "", object_type=kind.slug,
        object_id=obj.pk if obj else problem.object_id,
        object_name=str(getattr(obj, kind.name))[:255] if obj else problem.object_name, **said)


def _number(tenant) -> int:
    return NumIdSequence.next_value(tenant.pk, Problem._meta.label_lower)


def _new(user, tenant, kind, obj, rule, *, affected, **said) -> ProblemReport:
    now, number = timezone.now(), _number(tenant)
    problem = Problem(
        tenant=tenant, number=number, object_type=kind.slug, object_id=obj.pk,
        object_name=str(getattr(obj, kind.name))[:255], site_id=kind.site_of(obj), rule=rule,
        team=rule.team, team_name=rule.team.name, affected=affected, created_at=now)
    problem.save(force_insert=True)
    made = _made(user, tenant, problem, number, kind, obj, now, affected=affected, rule=rule,
                 team_name=rule.team.name, **said)
    _event(problem, E.REPORTED, actor=Actor(user), report=made, reporter=True)
    _ask(problem, now)
    problem.save(update_fields=["looked_at"])
    _soon(problem)
    return made


def _join(user, problem, kind, obj, rule, knows, *, affected, **said) -> ProblemReport:
    """``rule``: that of the object now. ``knows``: this person may know that the
    problem was there before."""
    now = timezone.now()
    made = _made(user, problem.tenant, problem, _number(problem.tenant), kind, obj, now,
                 affected=affected, rule=rule or problem.rule,
                 team_name=problem.team_name if knows or rule is None else rule.team.name, **said)
    _event(problem, E.JOINED, actor=Actor(user), report=made, reporter=True)
    _wake(problem, rule, now, asked=_raise(problem, affected, now))
    _soon(problem)  # also when nothing follows: the answer takes as long
    return made


def _raise(problem, affected, now) -> bool:
    """More people are affected than was known. Only when it becomes everybody
    the team is asked again: True."""
    if RANK[affected] <= RANK[problem.affected]:
        return False
    problem.affected, asked = affected, False
    if affected == EVERYBODY:
        raised = _event(problem, E.RAISED)
        if problem.status == Problem.NEW:
            _ask(problem, now)
            asked = True
        else:
            tell.after_commit(tell.tell_taker, str(raised.pk))
    problem.save()
    return asked


# ─── the team ────────────────────────────────────────────────────────────────

def take(problem, actor: Actor, *, only_new=False, quiet=False, teams=None) -> Problem:
    """``actor`` works on it from now. ``only_new``: not when somebody has it.
    ``quiet``: the reporters get another message now. ``teams``: only while one
    of these has it."""
    with transaction.atomic():
        problem = _lock(problem) if only_new else _lock_open(problem)
        mine = problem.status == Problem.TAKEN and (
            only_new or (actor.user is not None and problem.taken_by_id == actor.user.pk))
        if mine or not problem.is_open or (teams is not None and problem.team_id not in teams):
            return problem
        first, now = problem.status == Problem.NEW, timezone.now()
        problem.status, problem.taken_by = Problem.TAKEN, actor.user
        problem.taken_by_contact, problem.taken_by_name = actor.contact, actor.name
        # Somebody else takes it over: for the reporters nothing changed.
        problem.taken_at = now if first else problem.taken_at
        problem.save()
        event = _event(problem, E.TAKEN, actor=actor)
        if first and not quiet:
            tell.after_commit(tell.tell_reporters, str(event.pk))
        _soon(problem)
        return problem


def hand_over(problem, actor: Actor, team) -> Problem:
    with transaction.atomic():
        problem, now = _lock_open(problem), timezone.now()
        if problem.team_id == team.pk:
            raise Refused(f"{team.name} already has this problem.")
        if not when.reaches_somebody(problem.tenant, team):
            raise Refused(f"Nobody in {team.name} can be reached by mail.")
        _move(problem, team, now, actor)
        problem.save()
        _soon(problem)
        return problem


def ask(problem, actor: Actor, text: str, report=None) -> ProblemEvent:
    """Whoever asks works on it: else the next person of the team gets a mail."""
    with transaction.atomic():
        take(problem, actor, only_new=True, quiet=report is None)
        problem = _lock_open(problem)
        event = _event(problem, E.ASKED, actor=actor, report=report, text=text)
        if report is None:
            event.asked_of = list(problem.reports.values_list("pk", flat=True))
            event.save(update_fields=["asked_of"])
        tell.after_commit(tell.tell_reporters, str(event.pk))
        return event


def note(problem, actor: Actor, text: str) -> ProblemEvent:
    """The parts in it are only mentioned, and who is named with @ hears of it.
    Neither changes who works on the problem."""
    with transaction.atomic():
        try:
            text = parts.take_in(actor.user, problem, text)
        except parts.Unknown as err:
            raise Refused(str(err)) from None
        event = _event(problem, E.NOTE, actor=actor, text=text)
        if "@" in text:
            tell.after_commit(tell.tell_named, str(event.pk))
        return event


#: One that is solved can still say what it was: a reporter may have closed it.
WITH_PARTS = (*Problem.OPEN, Problem.SOLVED)


def _lock_with_parts(problem) -> Problem:
    problem = _lock(problem)
    if problem.status not in WITH_PARTS:
        raise Refused("This problem is closed.")
    return problem


def suspect(problem, actor: Actor, kind, obj) -> Problem:
    """``kind``, ``obj``: as :func:`problems.parts.find` found them for this
    person."""
    with transaction.atomic():
        problem = _lock_with_parts(problem)
        row = parts.keep(problem, kind, obj)
        if not row.suspected:
            row.suspected = True
            row.save(update_fields=["suspected"])
            _event(problem, E.SUSPECTED, actor=actor, text=parts.token(row))
        return problem


def not_suspected(problem, actor: Actor, part) -> Problem:
    with transaction.atomic():
        problem = _lock_with_parts(problem)
        if problem.parts.filter(pk=part.pk, suspected=True).update(
                suspected=False, at_fault=False):
            _event(problem, E.NOT_SUSPECTED, actor=actor, text=parts.token(part))
        return problem


def _blame(problem, actor, chosen, seen) -> None:
    """``chosen``: what was at fault, of the suspected parts this person may
    view (``seen``). One they may not view stays as it is."""
    rows = list(problem.parts.filter(suspected=True, pk__in=seen))
    found = [r for r in rows if r.pk in chosen]
    if {r.pk for r in rows if r.at_fault} == {r.pk for r in found}:
        return
    for r in rows:
        r.at_fault = r.pk in chosen
        r.save(update_fields=["at_fault"])
    _event(problem, E.AT_FAULT, actor=actor, text=", ".join(parts.token(r) for r in found))


def at_fault(problem, actor: Actor, chosen, seen) -> Problem:
    """Said after it was solved."""
    with transaction.atomic():
        problem = _lock_with_parts(problem)
        if problem.status != Problem.SOLVED:
            raise Refused("Solve the problem first.")
        _blame(problem, actor, chosen, seen)
        return problem


def note_set(problem, actor: Actor, change_set, kind) -> ProblemEvent:
    event = _event(problem, kind, actor=actor)
    event.change_set = change_set
    event.save(update_fields=["change_set"])
    return event


def link_set(problem, actor: Actor, change_set):
    """``change_set``: one this person may view, or what makes a new one. The
    set."""
    with transaction.atomic():
        problem, made = _lock_with_parts(problem), callable(change_set)
        if made:
            change_set = change_set()
        _row, new = problem.change_sets.get_or_create(change_set=change_set)
        if new:
            note_set(problem, actor, change_set, E.SET_MADE if made else E.SET_LINKED)
        return change_set


def unlink_set(problem, actor: Actor, change_set) -> Problem:
    with transaction.atomic():
        problem = _lock_with_parts(problem)
        if problem.change_sets.filter(change_set=change_set).delete()[0]:
            note_set(problem, actor, change_set, E.SET_UNLINKED)
        return problem


def message(problem, actor: Actor, text: str) -> Problem:
    with transaction.atomic():
        if text:
            take(problem, actor, only_new=True)
        problem = _lock_open(problem)
        if problem.public_message != text:
            problem.public_message, problem.message_at = text, timezone.now() if text else None
            problem.save()
            _event(problem, E.MESSAGE, actor=actor, text=text)
        return problem


def solve(problem, actor: Actor, text: str = "", as_=Problem.SOLVED, chosen=(),
          seen=()) -> Problem:
    with transaction.atomic():
        problem, now = _lock_open(problem), timezone.now()
        problem.status, problem.solved_at, problem.solved_text = as_, now, text
        problem.save()
        if as_ == Problem.SOLVED:
            _blame(problem, actor, chosen, seen)
        event = _event(problem, E.SOLVED if as_ == Problem.SOLVED else E.NOT_A_PROBLEM,
                       actor=actor, text=text)
        tell.after_commit(tell.tell_reporters, str(event.pk))
        _soon(problem)
        return problem


def merge(problem, actor: Actor, into) -> Problem:
    """``problem`` is the same as ``into``: its reports go there, and their
    reporters hear from there."""
    if problem.pk == into.pk:
        raise Refused("Choose another problem.")
    with transaction.atomic():
        # Always in the same order, so two merges can't wait for each other.
        locked = {p.pk: p for p in (_lock(p) for p in sorted((problem, into), key=lambda p: p.pk))}
        problem, into, now = locked[problem.pk], locked[into.pk], timezone.now()
        if not problem.is_open or not into.is_open:
            raise Refused("Both problems must be open.")
        # What was asked and answered goes with the reports.
        ProblemEvent.objects.filter(problem=problem).filter(
            Q(report__isnull=False) | Q(kind=E.ASKED)).update(problem=into)
        ProblemReport.objects.filter(problem=problem).update(
            problem=into, team_name=into.team_name)
        problem.status, problem.solved_at, problem.merged_into = Problem.DUPLICATE, now, into
        problem.save()
        parts.copy_suspected(problem, into)
        for row in problem.change_sets.all():
            into.change_sets.get_or_create(change_set=row.change_set)
        problem.change_sets.all().delete()
        _event(problem, E.MERGED, actor=actor, text=f"Into {into.code}")
        _event(into, E.MERGED, actor=actor, text=f"{problem.code} added")
        _raise(into, problem.affected, now)
        _soon(into)
        return into


def _open_again(problem, now, after=None) -> None:
    if problem.team is None:
        raise Refused("The team of this problem was deleted. Report it again.")
    _untake(problem)
    problem.solved_at, problem.solved_text = None, ""
    problem.public_message, problem.message_at = "", None
    # What was thought to be at fault didn't solve it: suspected again.
    problem.parts.filter(at_fault=True).update(at_fault=False)
    _ask(problem, now, after)
    problem.save()
    _soon(problem)


def reopen(problem, actor: Actor) -> Problem:
    with transaction.atomic():
        problem = _lock(problem)
        if problem.is_open:
            raise Refused("This problem is open.")
        if problem.status == Problem.DUPLICATE:
            raise Refused("This problem was merged. Its reports are with the other one.")
        _event(problem, E.REOPENED, actor=actor)
        _open_again(problem, timezone.now())
        return problem


# ─── the reporter ────────────────────────────────────────────────────────────

def reply(report, user, text: str) -> ProblemEvent:
    with transaction.atomic():
        problem = _lock(report.problem)
        if not problem.is_open or report.works_at:
            raise Refused("This report is closed. Reopen it first.")
        event = _event(problem, E.REPLIED, actor=Actor(user), report=report, text=text, reporter=True)
        tell.after_commit(tell.tell_taker, str(event.pk))
        return event


def works_again(report, user) -> None:
    """Closes the problem when nobody else still has it, and tells the reporter
    the same either way."""
    with transaction.atomic():
        problem, now = _lock(report.problem), timezone.now()
        report.refresh_from_db()
        if not problem.is_open or report.works_at:
            raise Refused("This report is closed.")
        mine = problem.reports.filter(reporter=user, works_at__isnull=True)
        mine.update(works_at=now)
        event = _event(problem, E.WORKS, actor=Actor(user), report=report, reporter=True)
        if not problem.reports.filter(works_at__isnull=True).exists():
            problem.status, problem.solved_at, problem.solved_text = Problem.SOLVED, now, ""
            problem.save()
        tell.after_commit(tell.tell_taker, str(event.pk))
        _soon(problem)


def closed_at(report):
    """When it was over for this reporter; None while it isn't."""
    if report.works_at:
        return report.works_at
    return None if report.problem.is_open else report.problem.solved_at


def can_reopen(report, now=None) -> bool:
    at = closed_at(report)
    return (at is not None and at > (now or timezone.now()) - REOPEN_WITHIN
            and report.problem.status != Problem.DUPLICATE)


def _not_before(problem, user, now):
    """A reporter who opens and closes it in turn doesn't mail the team each
    time."""
    from oncall import steps

    again = problem.events.filter(
        kind=E.REOPENED, report__reporter=user, created_at__gt=now - 2 * REOPEN_ASKS).exists()
    last = steps.last_asked(problem) if again else None
    return last and last + REOPEN_ASKS


def reopen_report(report, user) -> None:
    check_limit(user)
    with transaction.atomic():
        problem, now = _lock(report.problem), timezone.now()
        report.refresh_from_db()
        report.problem = problem
        if closed_at(report) is None:
            raise Refused("This report is open.")
        if not can_reopen(report, now):
            raise Refused("It was closed more than 7 days ago. Report the problem again.")
        after = None if problem.is_open else _not_before(problem, user, now)
        problem.reports.filter(reporter=user).update(works_at=None)
        _event(problem, E.REOPENED, actor=Actor(user), report=report, reporter=True)
        if not problem.is_open:
            _open_again(problem, now, after)
        else:
            tell.after_commit(tell.tell_taker, str(problem.events.latest("created_at").pk))
