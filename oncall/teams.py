"""On-call in Microsoft Teams: who a message mentions, and the messages about
turns and reported problems.

All of it goes through the webhook of the channel, so there is no Teams app. A
mention needs the address somebody signs in to Microsoft with: the one they
filled in (``teams_address`` in :mod:`auth_api.user_prefs`), or else the email
address of the contact.
"""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

from django.utils import timezone

from core.tenant_lock import leave_out

from . import roster
from . import schedule as sc
from .models import ChannelPost, OnCallTeam

log = logging.getLogger("oncall.teams")

#: How many alerts one Acknowledge button names. More don't fit in an address.
MOST = 40
#: How long after its moment a message still goes out.
WINDOW = dt.timedelta(minutes=60)
#: How far back the one before is looked for, and how far ahead the end.
LOOK = dt.timedelta(days=9)


@dataclass(frozen=True)
class Mention:
    """``address`` is empty for somebody who can only be named."""

    name: str
    address: str
    teams: str


def plain(name) -> str:
    """A name in a card can't end the tag it stands in, nor be a link."""
    return " ".join(str(name or "").translate(str.maketrans("<>[]", "  ()")).split())


def _address(contact) -> str:
    from auth_api import user_prefs

    own = user_prefs.get(contact.user, "teams_address") if contact.user_id else ""
    return str(own or contact.email or "").strip()


def _said(contacts: dict, reached: dict) -> list[Mention]:
    """``reached`` is ``{contact id: [names of teams]}``."""
    return [Mention(plain(contacts[pk].name), _address(contacts[pk]),
                    " and ".join(plain(t) for t in teams))
            for pk, teams in reached.items()
            if pk in contacts and roster.unreachable(contacts[pk]) in (None, sc.NO_EMAIL)]


def on_call(teams, now=None) -> list[Mention]:
    """Who has these teams now: the person on call or the fallback. Nobody while
    a team waits for its hours."""
    from .steps import who_now

    now = now or timezone.now()
    book = roster.load(teams, now, now + LOOK)
    reached: dict = {}
    for team in book.teams:
        rules = book.rules[team.pk]
        who = who_now(team, rules, rules.spans(now, now + LOOK)[0], now)
        if who and who[0]:
            reached.setdefault(who[0], []).append(team.name)
    return _said(book.contacts, reached)


def mentions(channel, now=None) -> list[Mention]:
    """Who a message about an alert mentions in this channel. Never raises: the
    alert matters more than the name."""
    try:
        return on_call(channel.oncall_teams.select_related("tenant").order_by("name"), now)
    except Exception:  # noqa: BLE001 - said above
        log.exception("who is on call for channel %s", channel.name)
        return []


def acknowledge_url(alerts, event: str) -> str | None:
    """Where the Acknowledge button goes: the alerts page, which asks to sign in
    and to confirm. Not a personal link, as everybody in the channel sees it."""
    from core.public_url import link

    ids = [str(a.pk) for a in alerts if getattr(a, "pk", None)]
    if event == "resolved" or not ids or len(ids) > MOST:
        return None
    return link(f"/alerts?ack_ids={','.join(ids)}") or None


# ─── messages of their own ───────────────────────────────────────────────────

def _channels(**wanted):
    from monitoring.models import NotificationChannel

    return leave_out(NotificationChannel.objects.filter(
        enabled=True, kind="teams", tenant__is_active=True, oncall_teams__isnull=False, **wanted,
    ), "tenant").select_related("tenant").distinct()


def _once(channel, team, at, send, problem=None) -> bool:
    """Send this unless the channel had it. One that fails is tried again."""
    row, new = ChannelPost.objects.get_or_create(
        channel=channel, team=team, problem=problem, at=at,
        defaults={"tenant_id": channel.tenant_id})
    if not new:
        return False
    try:
        send()
    except Exception:  # noqa: BLE001 - one channel must not break the others
        row.delete()
        log.exception("on-call message to channel %s", channel.name)
        return False
    return True


def _change(spans, now) -> tuple | None:
    """``(the span that began, who was on call before)`` when that is somebody
    else, or nobody. Closed hours in between don't count: the same person on Friday
    and on Monday is no change. The contact of a gap is who can't be reached."""
    before = None
    for i, span in enumerate(s for s in spans if s.state != sc.OFF_HOURS):
        who = span.contact if span.state == sc.ON else None
        if span.start <= now < span.end:
            fresh = i and who != before and now - WINDOW < span.start
            return (span, before) if fresh else None
        before = who
    return None


def _turn_text(team, span, before, book, now, tenant) -> tuple[str, list]:
    from auth_api.user_prefs import Clock

    from .steps import who_now

    called = plain(team.name)
    if span.state == sc.ON:
        who = _said(book.contacts, {span.contact: [team.name]})
        text = f"New person on call for {called}"
        if span.end < now + LOOK:
            text += f", until {Clock(None, tenant).at(span.end)}"
        text += "."
    else:
        who, (asked, why) = [], who_now(team, book.rules[team.pk], span, now)
        text = f"Nobody is on call for {called} now."
        if asked in book.contacts:
            text += (f" The {'standby' if why == 'standby' else 'fallback'} is "
                     f"{plain(book.contacts[asked].name)}.")
    was = roster.named(book, before)
    if was:
        text += f" Before: {plain(was['name'])}."
    return text, who


def _turns(now) -> int:
    from monitoring.notify import post_card

    by_tenant: dict = {}
    for channel in _channels(oncall_turns=True):
        by_tenant.setdefault(channel.tenant_id, []).append(channel)
    n = 0
    for channels in by_tenant.values():
        teams = OnCallTeam.objects.filter(channels__in=channels).distinct().select_related("tenant")
        book, spans = roster.spans(teams, now - LOOK, now + LOOK, now)
        changes = {t.pk: (t, *c) for t in book.teams if (c := _change(spans[t.pk], now))}
        if not changes:
            continue
        for channel in channels:
            for pk in channel.oncall_teams.values_list("pk", flat=True):
                if pk not in changes:
                    continue
                team, span, before = changes[pk]
                text, who = _turn_text(team, span, before, book, now, channel.tenant)
                n += _once(channel, team, span.start, lambda c=channel, t=text, w=who, p=pk:
                           post_card(c, t, w, path=f"/on-call/{p}", action="Open the team"))
    return n


def problem_text(p) -> str:
    """A reported problem in one line, for a chat or a pager."""
    at = f" at {plain(p.site.name)}" if p.site else ""
    return (f"Reported problem {p.code}: {plain(p.object_name)}{at}. "
            f"Affected: {p.get_affected_display()}.")


def post_problems(tenant_id=None, now=None) -> int:
    """Reported problems, when the people on call are asked too: at once, or when
    the hours of the rule begin."""
    from monitoring.notify import post_card
    from problems.models import Problem

    now = now or timezone.now()
    rows = Problem.objects.filter(
        status=Problem.NEW, looked_at__lte=now, looked_at__gt=now - WINDOW, team__isnull=False)
    if tenant_id is not None:
        rows = rows.filter(tenant=tenant_id)
    rows = list(rows.select_related("team__tenant", "site").order_by("looked_at"))
    if not rows:
        return 0
    n = 0
    for channel in _channels(oncall_problems=True, tenant__in={p.tenant_id for p in rows}):
        teams = set(channel.oncall_teams.values_list("pk", flat=True))
        for p in rows:
            if p.team_id not in teams or p.tenant_id != channel.tenant_id:
                continue
            n += _once(channel, p.team, p.looked_at, lambda c=channel, p=p: post_card(
                c, problem_text(p), on_call([p.team], now), path=f"/problems/{p.pk}",
                action="Open the problem"), problem=p)
    return n


def run_all(now=None) -> int:
    """Every minute. Returns how many messages went out."""
    now = now or timezone.now()
    ChannelPost.objects.filter(created_at__lt=now - 2 * LOOK).delete()
    n = 0
    for part in (_turns, lambda at: post_problems(now=at)):
        try:
            n += part(now)
        except Exception:  # noqa: BLE001 - one part must not stop the other
            log.exception("on-call messages in Teams")
    return n
