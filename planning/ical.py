"""The calendar as an iCalendar feed - subscribe from Outlook/Google/Apple.

Calendar clients cannot send an ``Authorization`` header, so the feed accepts a
Danbyte **API token** as ``?token=`` - the same revocable, tenant-scoped tokens
scripts use, validated identically (hash lookup, expiry, active user). Use a
dedicated token for a subscription: it rides in a URL, and revoking it kills
just the feed.

The data is :func:`planning.calendar.calendar_payload` - the exact rows the
on-screen calendar shows that token's user, RBAC and all.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from core.ical import calendar, escape, stamp


def _all_day(uid: str, summary: str, start: str, end_exclusive: str,
             description: str = "") -> list[str]:
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}@danbyte",
        f"DTSTART;VALUE=DATE:{start.replace('-', '')}",
        f"DTEND;VALUE=DATE:{end_exclusive.replace('-', '')}",
        f"SUMMARY:{escape(summary)}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{escape(description)}")
    lines.append("END:VEVENT")
    return lines


def _stamp(iso: str) -> str:
    """ISO datetime → iCal UTC form (``20260814T220000Z``)."""
    d = datetime.fromisoformat(iso)
    return stamp(timezone.make_aware(d) if timezone.is_naive(d) else d)


def _next_day(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def _resolve_token(request):
    """The (user, token) behind ``?token=`` - mirroring the header auth's
    checks so a feed token is not a weaker class of credential."""
    key = request.GET.get("token", "")
    if not key:
        return None
    from auth_api.models import ApiToken, hash_api_key

    token = (
        ApiToken.objects.select_related("user", "tenant")
        .filter(key_hash=hash_api_key(key))
        .first()
    )
    if token is None or token.is_expired or not token.user.is_active:
        return None
    # Same rule as the header auth: a token whose tenant is gone for its
    # user is dead, not moved elsewhere (#442).
    from auth_api.token_auth import token_tenant_allowed

    if not token_tenant_allowed(token):
        return None
    return token


@require_GET
def calendar_ics(request):
    """``?token=<api token>[&days=60][&board=<id>]`` - an iCal feed of the
    same window the calendar page shows."""
    token = _resolve_token(request)
    if token is None:
        return JsonResponse({"detail": "A valid API token is required."}, status=401)

    # The scoped querysets read the user, the token's tenant and
    # ``query_params`` off the request, exactly as the JSON endpoint would -
    # this is a plain Django view, so provide DRF's alias explicitly.
    request.user = token.user
    request.auth = token
    request.query_params = request.GET
    from .calendar import may_open

    if not may_open(token.user, token.tenant):
        return JsonResponse({"detail": "Nothing on the calendar is for you to see."}, status=403)

    try:
        days = min(max(int(request.GET.get("days", "60")), 7), 366)
    except ValueError:
        days = 60
    today = timezone.localdate()
    start, end = today - timedelta(days=7), today + timedelta(days=days)

    from .calendar import calendar_payload

    data = calendar_payload(request, start, end, request.GET.get("board"))

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Danbyte//Planning//EN",
        f"X-WR-CALNAME:Danbyte - {escape(token.tenant.name)}",
    ]
    for t in data["tasks"]:
        s = t["start_date"] or t["due_date"]
        e = t["due_date"] or t["start_date"]
        lines += _all_day(
            f"task-{t['id']}",
            t["title"],
            s,
            _next_day(e),
            f"{t['board_name']} · {t['status_name']}",
        )
    for m in data["milestones"]:
        lines += _all_day(
            f"milestone-{m['id']}",
            f"Milestone: {m['name']}",
            m["due_date"],
            _next_day(m["due_date"]),
            m["board_name"],
        )
    for c in data["changes"]:
        lines += _all_day(
            f"change-{c['id']}",
            f"Planned change: {', '.join(c['fields']) or 'fields'}",
            c["effective_date"],
            _next_day(c["effective_date"]),
            f"Task: {c['task_title']}",
        )
    for e in data["events"]:
        kind = "Outage" if e["kind"] == "outage" else "Maintenance"
        # An occurrence of a repeating event is its own entry.
        uid = e["id"] if not e.get("recurrence_summary") else (
            f"{e['id']}-{_stamp(e['starts_at'])}"
        )
        lines += [
            "BEGIN:VEVENT",
            f"UID:event-{uid}@danbyte",
            f"DTSTART:{_stamp(e['starts_at'])}",
            f"DTEND:{_stamp(e['ends_at'] or e['etr'] or e['starts_at'])}",
            f"SUMMARY:{escape(f'{kind}: {e['name']}')}",
            f"DESCRIPTION:{escape((e['provider_name'] or 'Internal') + ' · ' + e['status_name'])}",
            "END:VEVENT",
        ]
    for e in data["change_sets"]:
        lines += [
            "BEGIN:VEVENT",
            f"UID:change-set-{e['id']}@danbyte",
            f"DTSTART:{_stamp(e['starts_at'])}",
            f"DTEND:{_stamp(e['ends_at'])}",
            f"SUMMARY:{escape(('Change: ' if e['approved'] else 'Not approved: ') + e['name'])}",
            f"DESCRIPTION:{escape(' · '.join(x for x in (e['status_name'], *e['sites'], e['impact']) if x))}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")

    return HttpResponse(calendar(lines), content_type="text/calendar; charset=utf-8")
