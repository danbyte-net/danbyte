"""Keeping PagerDuty and Danbyte the same after an alert was sent (#245).

Every alert a PagerDuty channel sends gets a :class:`~monitoring.models.PagerDutyIncident`,
and the row goes when PagerDuty has heard that it is over. So the row says what
this channel reported, whatever its filters are now.

**Danbyte to PagerDuty.** Acknowledging an alert queues :func:`push`, which
tells PagerDuty with an event. A row whose ``acked_at`` is empty while its alert
is acknowledged has still to be told, so the job of every minute sends what
failed or got lost. PagerDuty has no event that takes an acknowledgement back.

**PagerDuty to Danbyte.** Danbyte asks, so PagerDuty needs no way in. While a
channel with an API key has open alerts that nobody acknowledged, the job reads
which incidents are acknowledged. One counts when a person did it, after the
alert was sent, and it is not the one an operator took back here. The writer
above isn't called for it (``source``), so it never goes round.

**Reported problems** (:mod:`problems`) go to a channel that has their team, with
the same rows and the same job. Each time a team is asked is an incident of its
own, so PagerDuty calls again when a problem is handed over or opened again, and
the end of the one before can't close it.

An event that is sent twice changes nothing in PagerDuty, so nothing is locked
while it answers.

docs/architecture/on-call.md
"""
from __future__ import annotations

import datetime as dt
import logging
import random
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import chain

from django.core.cache import cache
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.tenant_lock import leave_out

from .pagerduty import SLACK, UNREADABLE, PagerDutyError, ask, events_url

log = logging.getLogger("monitoring.pagerduty")

#: The name PagerDuty has as the source of an acknowledgement.
SYSTEM = "pagerduty"
#: Events for one channel in one round. PagerDuty takes about 120 a minute.
EVENTS = 100
#: How long one round may take, in seconds. Less than the minute between two.
BUDGET = 45
#: The end of an alert is sent again by the job after this, and until this.
AGAIN, GIVE_UP = dt.timedelta(minutes=1), dt.timedelta(days=1)
#: How long a channel is left alone, in seconds: first and at most when
#: PagerDuty is asked too often, and when it refuses the key.
WAIT, LONGEST = 60, 900
#: The largest page, and how many are read: of incidents, and of the alerts in
#: one incident.
PAGE, PAGES, ALERT_PAGES = 100, 10, 3
#: In how many incidents one round looks for their alerts.
LOOKUPS = 40


def _rows(channel):
    from .models import PagerDutyIncident

    return PagerDutyIncident.objects.filter(channel=channel)


def channels(tenant_id=None) -> list:
    from .models import NotificationChannel

    rows = leave_out(NotificationChannel.objects.filter(
        kind="pagerduty", enabled=True, tenant__is_active=True))
    if tenant_id is not None:
        rows = rows.filter(tenant=tenant_id)
    return list(rows.select_related("tenant"))


# ─── what a channel reported ─────────────────────────────────────────────────

@contextmanager
def reported(channel, alert, event: str):
    """Round the sending of an alert. Never keeps it from going out."""
    row = _keep(channel, alert, event)
    yield
    if row is None:
        return
    try:
        if event == "resolved":
            _rows(channel).filter(pk=row.pk).delete()
        else:
            _meanwhile(channel, row)
    except Exception:  # noqa: BLE001 - the alert went out; the job does the rest
        log.exception("PagerDuty channel %s after an alert", channel.pk)


def _keep(channel, alert, event):
    if getattr(alert, "pk", None) is None or alert.tenant_id != channel.tenant_id:
        return None
    now = timezone.now()
    try:
        with transaction.atomic():
            if event == "resolved":
                row = _rows(channel).filter(alert=alert).first()
                if row is not None:
                    # Until PagerDuty took it. When it doesn't, the job sends it.
                    row.over_at = now
                    row.save(update_fields=["over_at"])
                return row
            # One that was over and is sent again is a new incident.
            _rows(channel).filter(alert=alert, over_at__isnull=False).delete()
            return _rows(channel).get_or_create(channel=channel, alert=alert, defaults={
                "tenant_id": channel.tenant_id, "dedup_key": alert.dedup_key, "sent_at": now})[0]
    except DatabaseError:
        log.exception("PagerDuty channel %s: the alert is not kept", channel.pk)
        return None


def _meanwhile(channel, row) -> None:
    """The alert may have been acknowledged, or be over, before PagerDuty had it:
    then PagerDuty didn't know the alert when it heard so."""
    from .models import Alert

    alert = Alert.objects.filter(pk=row.alert_id).only("status", "acknowledged_at").first()
    if alert is None:
        return
    if alert.status != "firing":
        _rows(channel).filter(pk=row.pk).update(over_at=timezone.now())
        send(channel, "resolve", row.dedup_key)
        _rows(channel).filter(pk=row.pk).delete()
    elif alert.acknowledged_at is not None and row.acked_at is None:
        push_soon(channel.tenant_id)


# ─── Danbyte to PagerDuty ────────────────────────────────────────────────────

def send(channel, action: str, key: str, **more) -> None:
    """One event. Raises when PagerDuty doesn't take it."""
    from . import notify

    cfg = channel.transport_config()
    notify._post(events_url(cfg), json={
        "routing_key": cfg.get("routing_key", ""), "event_action": action, "dedup_key": key, **more,
    }, timeout=notify._timeout(), proxies=notify._proxies())


def write_back(alert, acknowledged, **kwargs) -> None:
    """An alert was acknowledged, or that was taken back. Not called when it
    came from PagerDuty."""
    from .models import PagerDutyIncident

    rows = PagerDutyIncident.objects.filter(alert=alert)
    if not acknowledged:
        # So that acknowledging it again is sent again.
        rows.update(acked_at=None, cleared_at=timezone.now())
    elif rows.filter(acked_at__isnull=True).exists():
        push_soon(alert.tenant_id)


def push_soon(tenant_id) -> None:
    """:func:`push` in a job, once this is saved. One job for many alerts."""
    def go():
        from planning.notifications import enqueue

        try:
            if cache.add(f"pagerduty:push:{tenant_id}", 1, WAIT):
                enqueue(push, str(tenant_id), queue="high")
        except Exception:  # noqa: BLE001 - the job of every minute does it
            log.exception("PagerDuty is told later for tenant %s", tenant_id)

    transaction.on_commit(go)


def push(tenant_id: str) -> int:
    """Send what PagerDuty has not been told yet."""
    # First: what is saved from now on gets a job of its own.
    cache.delete(f"pagerduty:push:{tenant_id}")
    until = time.monotonic() + BUDGET
    return sum(_tell(c, until)[0] for c in channels(tenant_id))


def run_all() -> dict:
    """Every minute. Returns what it did, for the page of jobs."""
    from .models import PagerDutyIncident

    until = time.monotonic() + BUDGET
    # Where the end was held back, as in maintenance: nobody asks any more.
    PagerDutyIncident.objects.filter(
        alert__resolved_at__lt=timezone.now() - GIVE_UP, over_at__isnull=True).delete()
    done = {"channels": 0, "sent": 0, "read": 0, "failed": 0}
    for channel in _shuffled(channels()):
        sent, not_told = _tell(channel, until)
        read, not_read = poll(channel, until)
        done["channels"] += 1
        done["sent"] += sent
        done["read"] += read
        done["failed"] += not_told or not_read
    return done


def _shuffled(rows: list) -> list:
    """So that a slow one isn't always before the same others."""
    return random.sample(rows, len(rows))


def _tell(channel, until: float) -> tuple[int, bool]:
    """``(events sent, whether that failed)``. Never raises: one channel must not
    stop the others."""
    n = 0
    try:
        if _waits(channel, "events"):
            return 0, True
        for _event in chain(_alert_events(channel), _problem_events(channel)):
            n += 1
            if n >= EVENTS or time.monotonic() > until:
                break
    except Exception as exc:  # noqa: BLE001 - said above
        _failed(channel, "events", exc)
        return n, True
    return n, False


def _alert_events(channel):
    """Send them one by one."""
    from .models import Alert

    now = timezone.now()
    todo = Q(over_at__lt=now - AGAIN) | Q(
        over_at__isnull=True, acked_at__isnull=True, alert__status="firing",
        alert__acknowledged_at__isnull=False)
    # In another order each time, so one that is refused can't hold up the rest.
    for row in _shuffled(list(_rows(channel).filter(todo, alert__isnull=False)[:EVENTS])):
        if row.over_at is None:
            send(channel, "acknowledge", row.dedup_key)
            # Not when it was taken back in the meantime.
            _rows(channel).filter(pk=row.pk, cleared_at=row.cleared_at).update(
                acked_at=timezone.now())
            yield row
            continue
        # The next outage of the same check has the same key: it must stay open.
        if row.over_at > now - GIVE_UP and not Alert.objects.filter(
                tenant=channel.tenant_id, dedup_key=row.dedup_key, status="firing").exists():
            send(channel, "resolve", row.dedup_key)
        row.delete()
        yield row


# ─── reported problems ───────────────────────────────────────────────────────

def _problem_key(p) -> str:
    """Another one each time a team is asked."""
    return f"problem:{p.pk}:{int(p.looked_at.timestamp() * 1000) if p.looked_at else 0}"


def _teams(channel) -> set:
    return set(channel.oncall_teams.values_list("pk", flat=True)) if channel.oncall_problems else set()


def _problem_events(channel):
    """Make PagerDuty have what it should have of the problems, one by one."""
    from problems.models import Problem

    now, teams = timezone.now(), _teams(channel)
    known = _rows(channel).filter(problem__isnull=False)
    ids = set(known.values_list("problem", flat=True))
    if teams:
        ids |= set(Problem.objects.filter(
            tenant=channel.tenant_id, status=Problem.NEW, team__in=teams,
            looked_at__lte=now, looked_at__gt=now - _window()).values_list("pk", flat=True))
    for pk in _shuffled(list(ids)):
        yield from _problem(channel, pk, teams, now)


def _problem(channel, pk, teams, now):
    """What there is to send about one problem. It is read again after each
    event, as somebody may have changed it meanwhile."""
    for _again in range(4):
        p = _problem_now(channel, pk)
        row = _rows(channel).filter(problem=pk).first()
        wanted = (p is not None and p.is_open and p.team_id in teams
                  and p.looked_at is not None and p.looked_at <= now)
        if row is not None and (not wanted or row.dedup_key != _problem_key(p)):
            send(channel, "resolve", row.dedup_key)
            _rows(channel).filter(pk=row.pk, dedup_key=row.dedup_key).delete()
            yield "resolve"
        elif not wanted:
            return
        elif p.status == p.TAKEN:
            if row is None or row.acked_at is not None:
                return
            send(channel, "acknowledge", row.dedup_key)
            _rows(channel).filter(pk=row.pk).update(acked_at=timezone.now())
            yield "acknowledge"
        elif (row is not None and row.sent_at is not None) or p.looked_at <= now - _window():
            return
        else:
            yield _open_problem(channel, p)


def _window() -> dt.timedelta:
    """How long after its moment a problem still goes out."""
    from oncall.teams import WINDOW

    return WINDOW


def _problem_now(channel, pk):
    from problems.models import Problem

    return Problem.objects.filter(pk=pk, tenant=channel.tenant_id).select_related("site").first()


def _open_problem(channel, p) -> str:
    from core.public_url import link
    from oncall.teams import problem_text
    from problems.models import EVERYBODY

    at, key = timezone.now(), _problem_key(p)
    row, _made = _rows(channel).get_or_create(channel=channel, problem=p, defaults={
        "tenant_id": channel.tenant_id, "dedup_key": key})
    url = link(f"/monitoring/problems/{p.pk}")
    send(channel, "trigger", key, payload={
        "summary": problem_text(p), "source": p.object_name or p.code,
        "severity": "critical" if p.affected == EVERYBODY else "warning", "component": "problem",
    }, **({"links": [{"href": url, "text": "View in Danbyte"}]} if url else {}))
    _rows(channel).filter(pk=row.pk, dedup_key=key).update(sent_at=at)
    return "trigger"


# ─── PagerDuty to Danbyte ────────────────────────────────────────────────────

def _open_rows(channel):
    """What the channel sent and nobody has acknowledged."""
    return _rows(channel).filter(
        Q(alert__tenant=channel.tenant_id, alert__status="firing",
          alert__acknowledged_at__isnull=True)
        | Q(problem__tenant=channel.tenant_id, problem__status="new",
            problem__team__in=_teams(channel)),
        over_at__isnull=True, sent_at__isnull=False)


def poll(channel, until: float) -> tuple[int, bool]:
    """``(acknowledgements taken over, whether reading failed)``. Never raises."""
    if not channel.secret_set("api_key") or time.monotonic() > until:
        return 0, False
    n = 0
    try:
        if _waits(channel, "reading"):
            return 0, True
        waiting: dict = {}
        for row in _open_rows(channel):
            waiting.setdefault(row.dedup_key, []).append(row)
        if not waiting:
            return 0, False
        for key, ack in _acknowledged(channel, waiting, until):
            for row in waiting.get(key, ()):
                n += (_take_problem if row.problem_id else _take_over)(channel, row, ack)
        cache.delete(f"pagerduty:tries:reading:{channel.pk}")
        _say(channel, "")
    except Exception as exc:  # noqa: BLE001 - one channel must not stop the others
        _failed(channel, "reading", exc)
        if isinstance(exc, PagerDutyError):
            _say(channel, str(exc))
        return n, True
    return n, False


@dataclass(frozen=True)
class Ack:
    """An acknowledgement in PagerDuty: when by its clock, and by ours."""

    raw: dt.datetime
    at: dt.datetime
    who: str


def _acknowledged(channel, waiting: dict, until: float):
    """``(key, Ack)`` of the alerts in incidents that a person acknowledged."""
    cfg, first = channel.transport_config(), min(r.sent_at for rows in waiting.values() for r in rows)
    looked = 0
    for page in range(PAGES):
        data, ahead = ask(cfg, "/incidents", {
            # An alert can be older than the month that PagerDuty looks back.
            "statuses[]": "acknowledged", "date_range": "all", "sort_by": "created_at:desc",
            "limit": PAGE, "offset": page * PAGE})
        for incident in _dicts(data, "incidents"):
            ack = _last_ack(incident, ahead)
            if ack is None or ack.at < first - SLACK:
                continue
            keys, key = _known_keys(channel, incident)
            if keys is None:
                if looked >= LOOKUPS or time.monotonic() > until:
                    continue  # in the next round: what was looked at is kept
                looked += 1
                keys = _look_inside(cfg, incident)
                cache.set(key, keys, 86400)
            for k in keys:
                yield k, ack
        if data.get("more") is not True or time.monotonic() > until:
            return
    log.warning("PagerDuty channel %s: more than %s acknowledged incidents", channel.pk,
                PAGES * PAGE)


def _dicts(data: dict, name: str) -> list[dict]:
    rows = data.get(name)
    if not isinstance(rows, list):
        raise PagerDutyError(UNREADABLE)
    return [r for r in rows if isinstance(r, dict)]


def _last_ack(incident: dict, ahead) -> Ack | None:
    """The latest one by a person. An event, also one of ours, acknowledges as
    the service."""
    found = []
    acks = incident.get("acknowledgements")
    for a in acks if incident.get("status") == "acknowledged" and isinstance(acks, list) else ():
        who = a.get("acknowledger") if isinstance(a, dict) else None
        if not isinstance(who, dict) or who.get("type") not in ("user", "user_reference"):
            continue
        try:
            raw = parse_datetime(str(a.get("at") or ""))
        except ValueError:
            continue
        if raw is not None and timezone.is_aware(raw):
            found.append(Ack(raw, raw + ahead, _name(who)))
    return max(found, key=lambda a: a.raw, default=None)


def _name(who: dict) -> str:
    said = who.get("summary") or who.get("name")
    said = "".join(c if c.isprintable() else " " for c in said) if isinstance(said, str) else ""
    return " ".join(said.split())[:120]


def _known_keys(channel, incident: dict) -> tuple[list | None, str]:
    """The keys of the alerts in an incident, and where they are kept. None when
    it has to be looked into: PagerDuty names the key only without alerts below."""
    pk, key, counts = incident.get("id"), incident.get("incident_key"), incident.get("alert_counts")
    n = counts.get("all") if isinstance(counts, dict) else None
    if isinstance(key, str) and key and n in (None, 0, 1):
        return [key], ""
    if not isinstance(pk, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", pk):
        return [], ""
    at = f"pagerduty:inside:{channel.pk}:{pk}:{n if isinstance(n, int) else ''}"
    return cache.get(at), at


def _look_inside(cfg: dict, incident: dict) -> list[str]:
    keys: list[str] = []
    for page in range(ALERT_PAGES):
        try:
            data, _ahead = ask(cfg, f"/incidents/{incident['id']}/alerts",
                               {"limit": PAGE, "offset": page * PAGE})
        except PagerDutyError as exc:
            if exc.status == 404:  # merged into another one
                return []
            raise
        keys += [a["alert_key"] for a in _dicts(data, "alerts")
                 if isinstance(a.get("alert_key"), str)]
        if data.get("more") is not True:
            break
    return keys


def _counts(row, ack: Ack) -> bool:
    """Whether it is about this outage, and not one that was taken back here."""
    return (row.sent_at is not None and ack.at >= row.sent_at - SLACK
            and (row.seen_at is None or ack.raw > row.seen_at)
            and (row.cleared_at is None or ack.at > row.cleared_at))


def _take_over(channel, row, ack: Ack) -> int:
    """Acknowledge the alert of ``row``, if it is still open."""
    from .alerts import set_acknowledged
    from .models import Alert, PagerDutyIncident

    with transaction.atomic():
        alert = Alert.objects.select_for_update(of=("self",)).filter(
            pk=row.alert_id, tenant=channel.tenant_id, status="firing",
            acknowledged_at__isnull=True).first()
        row = _rows(channel).filter(pk=row.pk).first()
        if alert is None or row is None or not _counts(row, ack):
            return 0
        _seen(channel, row, ack, PagerDutyIncident.objects.filter(alert=alert))
        set_acknowledged(alert, True, source=SYSTEM, other=_said(ack))
    return 1


def _said(ack: Ack) -> str:
    return f"{ack.who or 'Somebody'} (PagerDuty)"


def _take_problem(channel, row, ack: Ack) -> int:
    """Whoever acknowledged it in PagerDuty takes the problem, if nobody has it."""
    from problems.models import Problem
    from problems.work import Actor, take

    from .models import PagerDutyIncident

    with transaction.atomic():
        p = Problem.objects.select_for_update(of=("self",), no_key=True).filter(
            pk=row.problem_id, tenant=channel.tenant_id, status=Problem.NEW,
            team__in=_teams(channel)).first()
        row = _rows(channel).filter(pk=row.pk).first()
        if p is None or row is None or row.dedup_key != _problem_key(p) or not _counts(row, ack):
            return 0
        _seen(channel, row, ack, PagerDutyIncident.objects.filter(problem=p))
        take(p, Actor(name=_said(ack)), only_new=True)
    return 1


def _seen(channel, row, ack: Ack, everywhere) -> None:
    """Both sides have it now. The other PagerDuty channels that sent it hear of
    it. Then this one does too: two channels of one account see each other's
    incidents, so it may have been the other one's. That event changes nothing
    when it wasn't."""
    alone = not everywhere.exclude(pk=row.pk).exists()
    _rows(channel).filter(pk=row.pk).update(
        seen_at=ack.raw, acked_at=timezone.now() if alone else None)
    if not alone:
        push_soon(channel.tenant_id)


# ─── when it doesn't work ────────────────────────────────────────────────────

def _say(channel, text: str) -> None:
    """What the channel shows. Not in the change log."""
    if channel.sync_error != text:
        type(channel).objects.filter(pk=channel.pk).update(sync_error=text)


def forget_errors(channel) -> None:
    channel.sync_error = ""
    try:
        cache.delete_many([f"pagerduty:{what}:{of}:{channel.pk}"
                           for what in ("wait", "tries") for of in ("events", "reading")])
    except Exception:  # noqa: BLE001 - they end by themselves
        log.warning("PagerDuty channel %s still waits", channel.pk)


def _waits(channel, what: str) -> bool:
    return cache.get(f"pagerduty:wait:{what}:{channel.pk}") is not None


def _failed(channel, what: str, exc) -> None:
    """Write it down, without what PagerDuty or the exception said, and leave the
    channel alone when PagerDuty asks for that."""
    from .notify import DeliveryError, ReceiverUnreachable

    status = getattr(exc, "status", None)
    if isinstance(exc, (DeliveryError, ReceiverUnreachable, PagerDutyError)):
        log.warning("PagerDuty channel %s, %s: %s", channel.pk, what, status or "no answer")
    else:
        log.exception("PagerDuty channel %s, %s", channel.pk, what)
    if status == 429:
        tries_key = f"pagerduty:tries:{what}:{channel.pk}"
        tries = cache.get(tries_key) or 0
        cache.set(tries_key, tries + 1, 2 * LONGEST)
        seconds = max(WAIT * 2 ** min(tries, 4), getattr(exc, "retry_after", None) or 0)
    elif status is not None and 400 <= status < 500:
        seconds = LONGEST
    else:
        return
    cache.set(f"pagerduty:wait:{what}:{channel.pk}", 1, min(seconds, LONGEST))
