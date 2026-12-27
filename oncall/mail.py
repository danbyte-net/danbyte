"""What the on-call mails say (:mod:`oncall.steps` sends them)."""
from __future__ import annotations

import datetime as dt

from django.utils import timezone

from core import email as ek

from .models import AlertDelivery as Delivery

#: Alerts listed in one mail. The page of the link has them all.
LISTED = 50

_WHY = {
    Delivery.ON_CALL: "You are on call for {team}.",
    Delivery.STANDBY: "Nobody acknowledged yet. You are on standby for {team}.",
    Delivery.SECOND: "Nobody acknowledged yet. You are the second for {team}.",
    Delivery.FALLBACK: "You are the fallback for {team}.",
    Delivery.GAP: "Nobody is on call for {team} now. You are the fallback.",
}


#: The same about a problem somebody reported.
_WHY_PROBLEM = {
    Delivery.STANDBY: "Nobody took it yet. You are on standby for {team}.",
    Delivery.SECOND: "Nobody took it yet. You are the second for {team}.",
}


def _once(rows) -> list:
    """The alerts of these messages, each once."""
    return list({d.alert_id: d.alert for d in rows if d.alert_id}.values())


def _problems(rows) -> list:
    """The reported problems of these messages, each once."""
    return list({d.problem_id: d.problem for d in rows
                 if getattr(d, "problem_id", None)}.values())


def _why(delivery) -> str:
    about = _WHY_PROBLEM if getattr(delivery, "problem_id", None) else {}
    return (about.get(delivery.reason) or _WHY[delivery.reason]).format(team=delivery.team.name)


def _problem_parts(problems, clock) -> list:
    from problems.tell import oncall_facts

    parts = []
    for p in problems[:LISTED]:
        facts, text = oncall_facts(p, clock)
        parts.append(ek.facts(facts))
        if text:
            parts.append(ek.quoted(text, "What is wrong"))
        parts.append(ek.link(f"/monitoring/problems/{p.pk}", "Open the problem"))
    if len(problems) > LISTED:
        parts.append(ek.small(f"And {len(problems) - LISTED} more."))
    return parts


def _closed_text(problem) -> str:
    return "is not a problem" if problem.status == problem.NOT_A_PROBLEM else "is solved"


def alert_title(alert) -> str:
    """"HTTPS is down", or what is wrong with the certificate or key."""
    from monitoring.notify import _alert_specific, _check

    return _alert_specific(alert) or f"{_check(alert)} is {alert.check_status}"


def _was(alert) -> str:
    """The same, for one that is over."""
    from monitoring.notify import _alert_specific, _check

    return _alert_specific(alert) or f"{_check(alert)} was {alert.check_status}"


def alert_target(alert) -> str:
    device = getattr(alert.target_ip, "assigned_device", None)
    return f"{alert.where}, {device.name}" if device else alert.where


def _summary(alerts, event) -> str:
    from monitoring.notify import _alert_summary, _at, _group_summary

    if len(alerts) > 1:
        return _group_summary(alerts, event)
    at = _at(alerts[0].target_ip)
    return _alert_summary(alerts[0], event, alerts[0].where) + (f", {at}" if at else "")


def _table(alerts, heading="", title=alert_title) -> ek.Part:
    from monitoring.notify import _severity_kind

    return ek.listing(
        ["Target", "Alert", "Severity"],
        [[alert_target(a), title(a), (a.severity, _severity_kind(a.severity))]
         for a in alerts[:LISTED]], heading=heading, more=max(0, len(alerts) - LISTED))


def prepare(mail) -> None:
    """Read what the mail says besides its rows: how long until the next person
    is asked, and the turns that begin."""
    from . import roster
    from .models import OnCallAlert
    from .steps import LAST, _about

    steps = {(d.subject_id, d.team_id): d.team.step_minutes
             for d in mail.rows if d.step and d.step < LAST}
    if steps and OnCallAlert.objects.filter(
            _about({k[0] for k in steps}), state=OnCallAlert.WAITING).exists():
        mail.next_minutes = min(steps.values())
    teams = {d.team_id: d.team for d in mail.rows if d.reason == Delivery.HANDOVER}
    if teams:
        now = roster.now_of(list(teams.values()), timezone.now())
        for pk, team in teams.items():
            mail.turns[pk] = now[pk], OnCallAlert.objects.filter(
                team=team, alert__status="firing").exclude(state=OnCallAlert.OVER).count()


def compose(mail) -> ek.Composed:
    """One mail about all of ``mail.rows``: the alerts and problems to take, then
    what is over, root causes, and the turn that begins."""
    from auth_api.user_prefs import Clock
    from monitoring.notify import _alert_facts, _root_cause_text

    rows = mail.rows
    clock = Clock(mail.contact.user, rows[0].team.tenant)
    asking = [d for d in rows if d.step]
    alerts, problems = _once(asking), _problems(asking)
    over = _once([d for d in rows if d.reason == Delivery.RESOLVED])
    closed = _problems([d for d in rows if d.reason == Delivery.RESOLVED])
    causes = {(d.incident_id, d.reason): d for d in rows if d.incident_id}.values()
    turns = [d for d in rows if d.reason == Delivery.HANDOVER]
    subjects, leads, parts = [], [], []
    path = action = ""

    leads += dict.fromkeys(_why(d) for d in asking)
    if alerts:
        subjects.append(_summary(alerts, "firing"))
        parts.append(ek.facts([
            (f[0], f[1](clock) if callable(f[1]) else f[1], *f[2:])
            for f in _alert_facts(alerts[0], alerts[0].where)])
            if len(alerts) == 1 else _table(alerts))
    if problems:
        subjects.append(f"Problem reported: {problems[0].object_name}" if len(problems) == 1
                        else f"{len(problems)} problems reported")
        parts += _problem_parts(problems, clock)
    if asking:
        if mail.next_minutes is not None:
            at = clock.at(timezone.now() + dt.timedelta(minutes=mail.next_minutes))
            does = "acknowledges" if alerts else "takes it"
            parts.append(ek.small(f"If nobody {does}, the next person gets a mail at {at}."))
        # After the #: browsers don't send it, so it stands in no log.
        path = f"/acknowledge#{mail.token}"
        action = ("Acknowledge" if alerts else "Take" if len(problems) == 1
                  else f"Take all {len(problems)} problems")
    for d in causes:
        event = "resolved" if d.reason == Delivery.RESOLVED else "opened"
        said = _root_cause_text(d.incident, event, "critical")
        subjects.append(said)
        if event == "opened":
            leads.append(f"{d.incident.device.name} is down. Other devices are down because of it.")
        else:
            leads.append(f"{d.incident.device.name} is up again.")
        if len(rows) > 1:
            parts.append(ek.says(said))
        path = path or f"/root-causes/{d.incident_id}"
        action = action or "Open the root cause"
    if over:
        subjects.append(_summary(over, "resolved"))
        if len(over) == 1 and not alerts:
            leads.append("This alert is over.")
            parts.append(ek.facts([("Target", alert_target(over[0])),
                                   ("Alert", _was(over[0])),
                                   ("Since", clock.at(over[0].opened_at)),
                                   ("Until", clock.at(over[0].resolved_at))]))
        else:
            if not alerts:
                leads.append("These alerts are over.")
            parts.append(_table(over, heading="Resolved", title=_was))
        path, action = path or "/alerts", action or "Open the alerts"
    for p in closed:
        said = f"{p}: {_closed_text(p)}"
        subjects.append(said)
        if len(rows) == 1:
            leads.append(f"The problem {_closed_text(p)}. You don't have to do anything.")
        else:
            parts.append(ek.says(said))
        if p.solved_text:
            parts.append(ek.quoted(p.solved_text, p.code))
        path = path or f"/monitoring/problems/{p.pk}"
        action = action or "Open the problem"
    for d in turns:
        subject, said, facts = _turn(d.team, *mail.turns[d.team_id], clock)
        subjects.append(subject)
        leads.append(said)
        parts.append(facts)
        path, action = path or "/monitoring/on-call", action or "Open on-call"
    return _laid_out(subjects[0], " ".join(leads), parts, path, action, [d.team for d in rows])


def _laid_out(subject, lead, parts, path, action, teams) -> ek.Composed:
    names = ", ".join(sorted({t.name for t in teams}))
    return ek.compose(
        subject, lead, *parts, path=path, action=action, kicker="On-call",
        why=f"You are in the on-call plan of {names}.",
        off=ek.Off("/monitoring/on-call", "Open on-call", "Monitoring, On-call"))


def _turn(team, now, waiting, clock) -> tuple:
    """Subject, first line and facts of a turn that begins."""
    after = now["next"]
    return (
        f"You are on call now: {team.name}", f"Your turn for {team.name} begins.",
        ek.facts([
            ("Until", clock.at(now["end"])),
            ("Then", (after["contact"] or {}).get("name", "Nobody") if after else ""),
            ("Open alerts", waiting or "")]))


def compose_test(team, contact) -> ek.Composed:
    return _laid_out(
        f"Test: on-call mail for {team.name}",
        f"This is a test: nothing is down. Alerts for {team.name} come to this address when "
        "you are on call.", [ek.facts([("Name", contact.name)])], "/monitoring/on-call",
        "Open on-call", [team])


def send(composed, contact, tenant_id) -> None:
    """Raises what went wrong."""
    ek.send_mail(composed, [contact.email], tenant=tenant_id, fail_silently=False,
                 reader=contact.user)
