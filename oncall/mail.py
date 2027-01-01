"""What the on-call mails say (:mod:`oncall.steps` sends them)."""
from __future__ import annotations

import datetime as dt

from django.utils import timezone

from core import email as ek

from . import roster
from . import schedule as sc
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


#: To the standby or the second, when nobody had it before them (#658).
_FIRST = {
    Delivery.STANDBY: "You are on standby.",
    Delivery.SECOND: "You are the second.",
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


def _why(delivery, first: dict) -> str:
    if delivery.pk in first:
        return f"{first[delivery.pk].format(team=delivery.team.name)} {_FIRST[delivery.reason]}"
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
        parts.append(ek.link(f"/problems/{p.pk}", "Open the problem"))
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


def _nobody_before(rows) -> dict:
    """Of these messages, those that are the first of their round to reach
    somebody: ``{id: why the person on call wasn't asked}``."""
    from .steps import _about

    if not rows:
        return {}
    before: dict = {}
    for d in Delivery.objects.filter(
            _about({r.subject_id for r in rows}), step__isnull=False).only(
            "alert", "problem", "team", "round", "step", "reason", "status"):
        before.setdefault((d.subject_id, d.team_id, d.round), []).append(d)
    out = {}
    for r in rows:
        others = [d for d in before.get((r.subject_id, r.team_id, r.round), ()) if d.pk != r.pk]
        if not any(d.status in Delivery.LIVE for d in others):
            out[r.pk] = ("The person on call for {team} can't be reached."
                         if any(d.reason == Delivery.ON_CALL for d in others)
                         else "Nobody is on call for {team} now.")
    return out


def prepare(mail) -> None:
    """Read what the mail says besides its rows: how long until the next person
    is asked, and the turns that come, begin or are over."""
    from .models import OnCallAlert
    from .steps import ABOUT_TURNS, LAST, _about

    steps = {(d.subject_id, d.team_id): d.team.step_minutes
             for d in mail.rows if d.step and d.step < LAST}
    if steps and OnCallAlert.objects.filter(
            _about({k[0] for k in steps}), state=OnCallAlert.WAITING).exists():
        mail.next_minutes = min(steps.values())
    mail.first = _nobody_before([d for d in mail.rows if d.step and d.reason in _FIRST])
    about = [d for d in mail.rows if d.reason in ABOUT_TURNS]
    if about:
        now = timezone.now()
        teams = list({d.team_id: d.team for d in about}.values())
        first = min([now, *(d.turn_at for d in about if d.turn_at)]) - sc.DAY
        book, spans = roster.spans(teams, first, now + sc.LOOK, now)
        for d in about:
            mail.turns[d.team_id, d.reason] = {
                **_around(book, spans[d.team_id], d, now),
                "waiting": OnCallAlert.objects.filter(
                    team=d.team, alert__status="firing").exclude(state=OnCallAlert.OVER).count()}


    for d in mail.rows:
        if d.reason == Delivery.AWAY:
            from .stepaway import facts

            mail.turns[d.hand_over_id, Delivery.AWAY] = facts(d.hand_over, timezone.now())

    changed = {d.team_id: d.team for d in mail.rows
               if d.reason in (Delivery.CHANGED, Delivery.BACK)}
    if changed:
        for team, state in roster.now_of(changed.values(), timezone.now()).items():
            mail.turns[team, Delivery.CHANGED] = {
                **state, "mine": (state["contact"] or {}).get("id") == str(mail.contact.pk)
                and state["state"] == sc.ON}


def _around(book, spans, d, now) -> dict:
    """The turn a mail is about, and who comes after it. ``end`` is None when
    nothing changes in the time looked at."""
    from .steps import turns_in

    turns = turns_in(spans)
    ended = d.reason == Delivery.ENDED
    at = now if d.reason == Delivery.HANDOVER else d.turn_at
    mine = [t for t in turns if t.contact == d.contact_id and (
        t.end == at if ended else t.start <= at < t.end)]
    turn = mine[0] if mine else None
    after = [t for t in turns if turn and t.line == turn.line and t.start >= turn.end]
    if after:
        # Of a mail that waited for the workday: who is on by now.
        nxt = max((t for t in after if t.start <= now), key=lambda t: t.start, default=after[0])
        after = nxt.contact, nxt.start
    elif turn:
        # The end of a shift: whoever the rules say.
        after = next(((s.contact if s.state == sc.ON else None, s.start) for s in spans
                      if s.end > max(turn.end, now if ended else turn.end)
                      and s.state != sc.OFF_HOURS), None)
    return {"start": at, "end": at if ended else turn and after and turn.end,
            "rotation": turn.rotation if turn else "", "next": after and {
                "contact": roster.named(book, after[0]), "start": after[1]}}


def compose(mail) -> ek.Composed:
    """One mail about all of ``mail.rows``: the alerts and problems to take, then
    what is over, root causes, and turns."""
    from auth_api.user_prefs import Clock
    from monitoring.notify import _alert_facts, _root_cause_text

    rows = mail.rows
    clock = Clock(mail.contact.user, rows[0].team.tenant)
    asking = [d for d in rows if d.step]
    alerts, problems = _once(asking), _problems(asking)
    over = _once([d for d in rows if d.reason == Delivery.RESOLVED])
    closed = _problems([d for d in rows if d.reason == Delivery.RESOLVED])
    causes = {(d.incident_id, d.reason): d for d in rows if d.incident_id}.values()
    turns = [d for d in rows if d.reason in _TURN]
    subjects, leads, parts = [], [], []
    path = action = ""

    leads += dict.fromkeys(_why(d, mail.first) for d in asking)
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
    for d in rows:
        if d.reason not in (*_HAND_OVER, Delivery.AWAY, Delivery.BACK):
            continue
        subject, said, more = (
            _away(d, mail.turns[d.hand_over_id, d.reason], str(mail.contact.pk), clock)
            if d.reason == Delivery.AWAY
            else _back(d, mail.turns[d.team_id, Delivery.CHANGED], clock)
            if d.reason == Delivery.BACK else _HAND_OVER[d.reason](d, clock))
        subjects.append(subject)
        leads.append(said)
        parts += more
        to, press = (f"/hand-over#{mail.token}", "Answer") if d.reason == Delivery.ASKED else (
            "/on-call", "Open on-call")
        if not path:
            path, action = to, press
        elif d.reason == Delivery.ASKED and path != to:
            parts.append(ek.link(to, press))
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
        path = path or f"/problems/{p.pk}"
        action = action or "Open the problem"
    for d in turns:
        subject, said, facts = _TURN[d.reason](d.team, mail.turns[d.team_id, d.reason], clock)
        subjects.append(subject)
        leads.append(said)
        parts.append(facts)
        path, action = path or "/on-call", action or "Open on-call"
    return _laid_out(subjects[0], " ".join(leads), parts, path, action, [d.team for d in rows])


def _laid_out(subject, lead, parts, path, action, teams) -> ek.Composed:
    names = ", ".join(sorted({t.name for t in teams}))
    return ek.compose(
        subject, lead, *parts, path=path, action=action, kicker="On-call",
        why=f"You are in the on-call plan of {names}.",
        off=ek.Off("/on-call", "Open on-call", "Organization, On-call"))


def _then(turn) -> str:
    return (turn["next"]["contact"] or {}).get("name", "Nobody") if turn["next"] else ""


def _begins(team, turn, clock) -> tuple:
    """Subject, first line and facts of a turn that begins."""
    return (
        f"You are on call now: {team.name}", f"Your turn for {team.name} begins.",
        ek.facts([
            ("Rotation", turn["rotation"]),
            ("Until", clock.at(turn["end"]) if turn["end"] else ""),
            ("Then", _then(turn)),
            ("Open alerts", turn["waiting"] or "")]))


def _comes(team, turn, clock) -> tuple:
    start = clock.at(turn["start"])
    return (
        f"On call from {start}: {team.name}", f"You are on call for {team.name} from {start}.",
        ek.facts([
            ("Rotation", turn["rotation"]), ("From", start),
            ("Until", clock.at(turn["end"]) if turn["end"] else ""),
            ("Then", _then(turn))]))


def _ended(team, turn, clock) -> tuple:
    after = turn["next"]
    if after is None or after["contact"] is None:
        then = "Nobody is on call after you."
    elif after["start"] > timezone.now():
        then = f"{_then(turn)} is on call from {clock.at(after['start'])}."
    else:
        then = f"{_then(turn)} is on call now."
    return (
        f"Your on-call turn is over: {team.name}",
        f"You are no longer on call for {team.name}. {then}",
        ek.facts([("Rotation", turn["rotation"]), ("Ended", clock.at(turn["end"])),
                  ("Open alerts", turn["waiting"] or "")]))


def _changed(team, state, clock) -> tuple:
    """Somebody took over, or gave it back: who is on call now."""
    if state["mine"]:
        subject, said = "You are on call now", f"You are on call for {team.name} now."
    elif state["state"] == sc.ON:
        subject = f"{state['contact']['name']} is on call now"
        said = f"{subject} for {team.name}, instead of you."
    else:
        subject, said = "You are no longer on call", f"You are no longer on call for {team.name}."
    return f"{subject}: {team.name}", said, ek.facts([
        ("Rotation", state["rotation"]),
        ("Until", clock.at(state["end"]) if state["end"] else ""), ("Then", _then(state))])


_TURN = {Delivery.BEFORE: _comes, Delivery.HANDOVER: _begins, Delivery.ENDED: _ended,
         Delivery.CHANGED: _changed}


def _asked(d, clock) -> tuple:
    """Subject, first line and parts of the question whether to take a turn."""
    row = d.hand_over
    who = row.asker.name
    return (
        f"{who} asks you to take an on-call turn: {d.team.name}",
        f"{who} asks you to take a turn for {d.team.name}. Nothing changes until you accept.",
        _turn_parts(row, clock, who))


def _turn_parts(row, clock, wrote="") -> list:
    return [ek.facts([("From", clock.at(row.start)), ("Until", clock.at(row.end))]),
            *([ek.quoted(row.note, wrote)] if row.note and wrote else [])]


def _answered(d, clock) -> tuple:
    row = d.hand_over
    who = row.contact.name
    if row.state == row.ACCEPTED:
        return (f"{who} takes your on-call turn: {d.team.name}",
                f"{who} accepted, and gets the alerts of {d.team.name} in this time.",
                _turn_parts(row, clock))
    return (f"{who} can't take your on-call turn: {d.team.name}",
            f"{who} declined. The turn for {d.team.name} is still yours.",
            _turn_parts(row, clock))


def _given(d, clock) -> tuple:
    row = d.hand_over
    start = clock.at(row.start)
    when = "now" if row.start <= timezone.now() else f"from {start}"
    return (f"You are on call {when}: {d.team.name}",
            f"{row.asker.name} handed you a turn for {d.team.name}.",
            _turn_parts(row, clock, row.asker.name))


def _away(d, turn, reader, clock) -> tuple:
    """Somebody can't be on call: who gets the alerts, which may be the reader.
    Never why."""
    who, team = d.hand_over.asker.name, d.team.name
    note = [ek.quoted(d.hand_over.note, who)] if d.hand_over.note else []
    mine = [r for r in turn["instead"] if r["contact"] == reader]
    if mine:
        start = mine[0]["start"]
        when = "now" if start <= timezone.now() else f"from {clock.at(start)}"
        return (f"You get the alerts {when}: {team}",
                f"{who} is away. You get the alerts of {team} instead.",
                [ek.facts([("From", clock.at(start)), ("Until", clock.at(mine[-1]["end"]))]),
                 *note])
    names = ", ".join(dict.fromkeys(r["name"] for r in turn["instead"] if not r["problem"]))
    return (f"{who} is away: {team}",
            f"{who} is away and gets no alerts of {team} in this time. You don't have to do "
            "anything.",
            [ek.facts([("From", clock.at(turn["start"])), ("Until", clock.at(turn["end"])),
                       ("Alerts go to", names or "Nobody who can be reached")]), *note])


def _back(d, state, clock) -> tuple:
    who, team = d.hand_over.asker.name, d.team.name
    on_call = state["contact"]["name"] if state["state"] == sc.ON else ""
    return (f"{who} is back: {team}", f"{who} is back. The plan of {team} counts again.",
            [ek.facts([("On call now", on_call),
                       ("Until", clock.at(state["end"]) if on_call and state["end"] else "")])])


_HAND_OVER = {Delivery.ASKED: _asked, Delivery.ANSWERED: _answered, Delivery.GIVEN: _given}


def compose_test(team, contact, sender: str) -> ek.Composed:
    """As a mail about an alert, with an example in it."""
    from types import SimpleNamespace

    from auth_api.user_prefs import Clock
    from core.public_url import MISSING, WHERE, public_url
    from monitoring.notify import _alert_facts

    example = SimpleNamespace(
        target_ip=None, kind="icmp", severity="critical", check_status="down",
        opened_at=timezone.now())
    clock = Clock(contact.user, team.tenant)
    return _laid_out(
        f"Test: on-call mail for {team.name}",
        f"This is a test: nothing is down. You don't have to do anything. Sent by {sender}.",
        [ek.small("An alert looks like this:"),
         ek.facts([(f[0], f[1](clock) if callable(f[1]) else f[1], *f[2:])
                   for f in _alert_facts(example, "192.0.2.10, only an example")]),
         ek.small("A real one has the button Acknowledge here." if public_url() else
                  f"{MISSING} A real one has no button Acknowledge until it is. "
                  f"Set it under {WHERE}.")],
        "/on-call", "Open on-call", [team])


def send(composed, contact) -> None:
    """Raises what went wrong."""
    # The tenant itself: whom the reader may see is asked with it.
    ek.send_mail(composed, [contact.email], tenant=contact.tenant, fail_silently=False,
                 reader=contact.user)
