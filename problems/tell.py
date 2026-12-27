"""Who hears of what, by bell and mail. Everything here runs as a job, after the
change is saved, so an answer takes as long whether or not anybody is told.

* The people on call: the steps of :mod:`oncall.steps`.
* A reporter: when their problem is taken, when they are asked, when it is over.
  One bell line and one mail for each, however often they reported it.
* Who has taken it: the bell, when a reporter writes or says it works again.
* Who is named with @ in a note, by bell and mail.
"""
from __future__ import annotations

import logging

from django.db import transaction

from core.told import why_no_mail

from .models import EVERYBODY, Problem, ProblemEvent

log = logging.getLogger("problems")

PREF = "notify_problems"
E = ProblemEvent
PLACE = "/monitoring/problems"


def after_commit(func, *args, queue="low") -> None:
    transaction.on_commit(lambda: _enqueue(func, args, queue))


def _enqueue(func, args, queue) -> None:
    from planning.notifications import enqueue

    enqueue(func, *args, queue=queue)


# ─── the people on call ──────────────────────────────────────────────────────

def run_steps(tenant_id: str) -> None:
    """Now, instead of with the next minute."""
    from monitoring import pagerduty_sync
    from oncall import steps, teams

    try:
        steps.run(tenant_id)
    finally:
        try:
            teams.post_problems(tenant_id)
        finally:
            pagerduty_sync.push(tenant_id)


# ─── the reporters ───────────────────────────────────────────────────────────

def _reports(event) -> list:
    """The first report of each person who hears of this."""
    rows = event.problem.reports.filter(
        works_at__isnull=True, reporter__is_active=True, created_at__lte=event.created_at,
    ).exclude(reporter=event.actor_id).select_related("reporter__profile")
    if event.report_id:
        rows = rows.filter(pk=event.report_id)
    elif event.kind == E.ASKED:
        rows = rows.filter(pk__in=event.asked_of)
    return list({r.reporter_id: r for r in rows.order_by("-created_at")}.values())


def _may_know(report) -> bool:
    """Still in the tenant, and may still view the object. One that is deleted
    can't be asked about any more."""
    from auth_api.people_api import member_q

    from .kinds import KINDS

    user, kind = report.reporter, KINDS.get(report.object_type)
    if not type(user)._default_manager.filter(member_q(report.tenant), pk=user.pk).exists():
        return False
    if kind is None or not kind.of_tenant(report.tenant).filter(pk=report.object_id).exists():
        return True
    return kind.seen(user, report.tenant).filter(pk=report.object_id).exists()


def reporter_words(event, report) -> dict:
    """What happened, for one reporter. It names the team, not the person."""
    about = f"{report.code}, {report.object_name}"
    team = report.team_name or "The team"
    if event.kind == E.TAKEN:
        return {"subject": f"Taken: {about}", "lead": f"{team} works on the problem you reported.",
                "action": "Open your report"}
    if event.kind == E.ASKED:
        return {"subject": f"Message about {about}",
                "lead": f"{team} wrote to you about the problem you reported.",
                "said": (event.text, team), "action": "Answer"}
    if event.kind == E.NOT_A_PROBLEM:
        return {"subject": f"Not a problem: {about}",
                "lead": f"{team} looked at your report and closed it as not a problem.",
                "said": (event.text, team), "action": "Open your report"}
    return {"subject": f"Solved: {about}", "lead": "The problem you reported is solved.",
            "said": (event.text, team), "action": "Open your report"}


def reporter_mail(words: dict, report, path: str):
    from core import email as ek

    text, who = words.get("said", ("", ""))
    parts = [ek.facts([("Problem", report.code), ("Object", report.object_name)])]
    if text:
        parts.insert(0, ek.quoted(text, who))
    return ek.compose(
        words["subject"], words["lead"], *parts, path=path, action=words["action"],
        why="You reported this problem.", off=ek.OWN_MAILS, kicker="Problems")


def tell_reporters(event_id: str) -> None:
    from core import email as ek
    from core.models import Notification

    event = E.objects.select_related("problem__tenant").filter(pk=event_id).first()
    if event is None:
        return
    tenant = event.problem.tenant
    for report in _reports(event):
        report.tenant = tenant
        if not _may_know(report):
            continue
        user, words = report.reporter, reporter_words(event, report)
        path = f"{PLACE}?tab=mine&report={report.pk}"
        Notification.push([user], kind="problem", title=words["subject"],
                          body=event.text or words["lead"], url=path, tenant=tenant)
        if not why_no_mail(user, PREF):
            ek.send_mail(reporter_mail(words, report, path), [user.email], tenant=tenant,
                         reader=user)


# ─── the one who works on it ─────────────────────────────────────────────────

_HEARD = {E.REPLIED: "Message on", E.WORKS: "Works again:", E.REOPENED: "Reopened:",
          E.RAISED: "Everybody is affected:"}


def tell_taker(event_id: str) -> None:
    """To who has taken it, or else to who asked last."""
    from core.models import Notification

    event = E.objects.select_related(
        "problem__tenant", "problem__taken_by", "report").filter(pk=event_id).first()
    if event is None:
        return
    problem = event.problem
    who = problem.taken_by
    if who is None and event.kind == E.REPLIED:
        asked = problem.events.filter(kind=E.ASKED, actor__isnull=False).select_related(
            "actor").order_by("-created_at").first()
        who = asked and asked.actor
    if who is None or not who.is_active or who.pk == event.actor_id:
        return
    name = event.report.reporter_name if event.report_id else ""
    Notification.push(
        [who], kind="problem", title=f"{_HEARD[event.kind]} {problem}",
        body=": ".join(t for t in (name, event.text) if t), tenant=problem.tenant,
        url=f"{PLACE}/{problem.pk}")


# ─── who is named in a note ──────────────────────────────────────────────────

def named_words(problem, who: str) -> dict:
    return {"subject": f"{who} mentioned you: {problem.code}, {problem.object_name}",
            "lead": f"{who} mentioned you in a note for the team."}


def named_mail(problem, who: str, text: str):
    from core import email as ek

    words = named_words(problem, who)
    return ek.compose(
        words["subject"], words["lead"], ek.quoted(text, who),
        ek.facts([("Problem", problem.code), ("Object", problem.object_name)]),
        path=f"{PLACE}/{problem.pk}", action="Open the problem",
        why="Somebody mentioned you.", off=ek.OWN_MAILS, kicker="Problems")


def tell_named(event_id: str) -> None:
    """Each reads the note as they may: a part they can't open has no name in
    their mail either."""
    from core import email as ek
    from core.models import Notification

    from .access import named_in
    from .parts import plain, sight_of

    event = E.objects.select_related(
        "problem__tenant", "problem__team__tenant", "actor").filter(pk=event_id).first()
    if event is None or event.actor is None:
        return
    problem = event.problem
    for user in named_in(event.text, event.actor, problem):
        text, words = plain(event.text, sight_of(user, problem)), named_words(
            problem, event.actor_name)
        Notification.push([user], kind="problem", title=words["subject"], body=text,
                          url=f"{PLACE}/{problem.pk}", tenant=problem.tenant)
        if not why_no_mail(user, PREF):
            ek.send_mail(named_mail(problem, event.actor_name, text), [user.email],
                         tenant=problem.tenant, reader=user)


# ─── the mail to the people on call ──────────────────────────────────────────

AFFECTS = {"me": "One person", "several": "Several people", EVERYBODY: "Everybody"}


def oncall_facts(problem: Problem, clock) -> tuple[list, str]:
    """The facts of a problem and what its first report says."""
    first = problem.first_report()
    return [
        ("Problem", problem.code), ("Object", problem.object_name),
        ("Site", problem.site.name if problem.site_id else ""),
        ("Affected", AFFECTS[problem.affected]),
        ("Reported", clock.at(problem.created_at)),
        ("By", first.reporter_name if first else ""),
    ], first.text if first else ""
