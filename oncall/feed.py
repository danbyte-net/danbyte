"""The calendar link: the shifts of a team, or somebody's own, for Outlook, Google
Calendar and Apple Calendar. They can't sign in, so the link is all the security
there is (docs/architecture/on-call.md#calendar):

* 32 random bytes, of which only the SHA-256 is stored. A new link ends the old.
* It belongs to one person, and shows what they may see at the time it is read.
* Whatever is wrong with it, the answer is the same.
* It reads and nothing else. Names and times are all there is in it.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.db.models import QuerySet
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_safe
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import permissions, serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from api.models import Contact
from auth_api import rbac
from auth_api.permissions import user_can_access_tenant
from core.ical import calendar, escape, stamp

from . import roster, workday
from . import schedule as sc
from .links import ENDED, digest, is_token, make_token
from .models import CalendarLink, OnCallTeam

#: Requests per address and minute, right or wrong. Programs ask every few hours.
PER_MINUTE = 60
#: Whole months, so that nothing in the file moves from one day to the next.
MONTHS_BACK, MONTHS_AHEAD = 1, 6

PATH = "/api/oncall/calendar.ics"


# ─── making and removing one ─────────────────────────────────────────────────

LINK = inline_serializer("OnCallCalendarLink", {
    "made_at": serializers.DateTimeField(
        allow_null=True, help_text="Null: there is no link."),
})
NEW_LINK = inline_serializer("OnCallNewCalendarLink", {
    "made_at": serializers.DateTimeField(),
    "path": serializers.CharField(help_text="Shown this once."),
})


def answer(request, tenant, team=None) -> Response:
    """The caller's own link to ``team``, or to their own shifts: GET says when it
    was made, POST makes a new one and ends the old, DELETE ends it."""
    from auth_api.models import ApiToken

    # As with API tokens: one that ends soon must not leave a link that doesn't.
    if isinstance(request.auth, ApiToken):
        raise PermissionDenied(
            "Calendar links are made from a signed-in session, not with a token.")
    mine = CalendarLink.objects.filter(tenant=tenant, user=request.user, team=team)
    if request.method == "DELETE":
        mine.delete()
        return Response(status=204)
    if request.method == "POST":
        key, key_hash = make_token()
        now = timezone.now()
        CalendarLink.objects.update_or_create(
            tenant=tenant, user=request.user, team=team,
            defaults={"key_hash": key_hash, "made_at": now})
        out = Response({"made_at": now, "path": f"{PATH}?key={key}"}, status=201)
    else:
        out = Response({"made_at": mine.values_list("made_at", flat=True).first()})
    out["Cache-Control"] = "no-store"
    return out


@extend_schema(methods=["GET"], responses=LINK, tags=["oncall"],
               summary="Your calendar link to your own shifts")
@extend_schema(methods=["POST"], request=None, responses={201: NEW_LINK}, tags=["oncall"],
               summary="Make a calendar link to your own shifts")
@extend_schema(methods=["DELETE"], responses={204: None}, tags=["oncall"],
               summary="Remove the calendar link to your own shifts")
@api_view(["GET", "POST", "DELETE"])
@permission_classes([permissions.IsAuthenticated])
def own_link(request):
    """A new link ends the one before."""
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    # Removing it is always possible.
    if request.method != "DELETE" and not rbac.has_action(
            request.user, tenant, "oncallteam", "view"):
        raise PermissionDenied("You may not see on-call teams.")
    return answer(request, tenant)


# ─── what is in it ───────────────────────────────────────────────────────────

def _month(day: dt.date, by: int) -> dt.datetime:
    n = day.year * 12 + day.month - 1 + by
    return dt.datetime(n // 12, n % 12 + 1, 1, tzinfo=dt.UTC)


def _source(span, name) -> str:
    """Where a turn comes from, as the on-call page says it."""
    if span.source == sc.SHIFT:
        return "Shift"
    if span.source in (sc.COVER, sc.AWAY_COVER):
        return f"Cover for {name(span.instead_of)}" if span.instead_of else "Cover"
    return f"Rotation {span.rotation}" if span.rotation else ""


def _event(uid: str, now, begins: str, ends: str, summary: str, more: str = "") -> list[str]:
    return [
        "BEGIN:VEVENT", f"UID:{uid}@danbyte", f"DTSTAMP:{stamp(now)}",
        f"DTSTART{begins}", f"DTEND{ends}", f"SUMMARY:{escape(summary)}",
        *([f"DESCRIPTION:{escape(more)}"] if more else []),
        # On call is not busy.
        "TRANSP:TRANSPARENT", "END:VEVENT",
    ]


def _holidays(kind, teams, shown, book, start, end, now) -> list[str]:
    """As days without a time. In somebody's own calendar only those on which
    they have a turn."""
    out = []
    for row in workday.holidays_of(teams, start, end, book.zones):
        day, ids = row["date"], row["team_ids"]
        if kind == "own":
            def touches(team, day=day):
                zone = ZoneInfo(book.zones[team])
                a, b = sc.instant(day, 0, zone), sc.instant(day, 1440, zone)
                return any(s.start < b and s.end > a for s in shown[team])

            ids = [str(t.pk) for t in teams if str(t.pk) in ids and touches(t.pk)]
        if ids:
            out += _event(f"oncall-{kind}-holiday-{day:%Y%m%d}-{ids[0]}", now,
                          f";VALUE=DATE:{day:%Y%m%d}", f";VALUE=DATE:{day + sc.DAY:%Y%m%d}",
                          f"Holiday: {row['name']}")
    return out


def write(title: str, teams, now, contact=None, own: bool = False) -> bytes:
    """The shifts of ``teams`` as a file. ``own``: only those of ``contact``.

    A turn is known by its team and its start. So one that gets longer, or that
    somebody else takes, is the same event with another end or name."""
    start, end = _month(now.date(), -MONTHS_BACK), _month(now.date(), MONTHS_AHEAD + 1)
    # A turn is at most 90 days: this finds where each begins and ends.
    first, last = start - sc.LOOK, end + sc.LOOK
    kind = "own" if own else "team"
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Danbyte//On-call//EN",
        "CALSCALE:GREGORIAN", f"NAME:{escape(title)}", f"X-WR-CALNAME:{escape(title)}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H",
    ]
    teams = list(teams) if contact is not None or not own else []
    book, found = roster.spans(teams, first, last, now)
    shown: dict = {}

    def name(who) -> str:
        return (roster.named(book, who) or {}).get("name", "")

    for team in teams:
        shown[team.pk] = seen = []
        # Standbys aren't written down when they are over, so the past has none.
        standbys = [s for s in book.rules[team.pk].standbys(first, last) if s.end > now]
        rows = [("", s) for s in found[team.pk]] + [("standby-", s) for s in standbys]
        for role, span in rows:
            if span.state == sc.OFF_HOURS or own and (
                    span.state == sc.GAP or span.contact != contact):
                continue
            # A gap that is over is nobody's to fill.
            if span.state == sc.GAP and span.end <= now:
                continue
            if span.end <= start or span.start >= end:
                continue
            seen.append(span)
            if span.state == sc.GAP:
                said, more = "Nobody on call", ""
            else:
                said = "Standby" if role else "On call"
                said += "" if own else f": {name(span.contact)}"
                more = f"Rotation {span.rotation}" if role and span.rotation else (
                    "" if role else _source(span, name))
            # Always the same person: no beginning, whatever the month.
            since = "open" if span.start <= first else int(span.start.timestamp())
            lines += _event(
                f"oncall-{kind}-{role}{team.pk}-{since}", now, f":{stamp(span.start)}",
                f":{stamp(span.end)}", f"{said}: {team.name}" if own else f"{said}, {team.name}",
                more)
    lines += _holidays(kind, teams, shown, book, start, end, now)
    return calendar([*lines, "END:VCALENDAR"])


# ─── the public address ──────────────────────────────────────────────────────

def _teams_of(link) -> QuerySet | None:
    """What this link shows now. None when it shows nothing any more."""
    user, tenant = link.user, link.tenant
    if not user_can_access_tenant(user, tenant) or not rbac.has_action(
            user, tenant, "oncallteam", "view"):
        return None
    teams = rbac.restrict_queryset(
        OnCallTeam.objects.filter(tenant=tenant), user, tenant, "oncallteam", "view")
    if link.team_id is None:
        return teams
    teams = teams.filter(pk=link.team_id)
    return teams if teams.exists() else None


def _file(key: str) -> bytes | None:
    if not is_token(key):
        return None
    link = CalendarLink.objects.filter(
        key_hash=digest(key), user__is_active=True, tenant__is_active=True,
        tenant__deleting_at__isnull=True,
    ).select_related("user__profile", "tenant", "team").first()
    teams = link and _teams_of(link)
    if teams is None:
        return None
    teams = teams.select_related("tenant", "holiday_calendar").order_by("name", "pk")
    now = timezone.now()
    if link.team_id is not None:
        return write(f"On call: {link.team.name}", teams, now)
    me = Contact.objects.filter(tenant=link.tenant, user=link.user).values_list(
        "pk", flat=True).first()
    return write(f"On call: {link.tenant.name}", teams, now, contact=me, own=True)


@require_safe
def calendar_ics(request):
    """``?key=``: the file behind a calendar link. No sign-in, no session."""
    from auth_api.login_api import _client_ip, _count_attempt

    if _count_attempt(f"oncall-calendar:{_client_ip(request)}", 60) > PER_MINUTE:
        out = JsonResponse({"detail": "Too many tries. Try again in a minute."}, status=429)
        out["Retry-After"] = "60"
    elif (body := _file(request.GET.get("key", ""))) is None:
        out = JsonResponse(ENDED, status=404)
    else:
        out = HttpResponse(body, content_type="text/calendar; charset=utf-8")
        out["Content-Disposition"] = 'inline; filename="on-call.ics"'
    out["Cache-Control"] = "private, no-store"
    return out
