"""One window onto everything that is scheduled.

A board answers "what is the team working on". The calendar answers a different
question - *when is work happening across the organisation* - so it reads across
boards by default and returns the three dated things planning knows about:

- **tasks**, which occupy a span (``start_date`` → ``due_date``) or a single day,
- **milestones**, which are a single dated target a board rolls up to,
- **planned changes**, whose ``effective_date`` is the day an object is meant to
  change - the entries an operator most wants to see before agreeing to work,
- **maintenance & outage events** (issue #20) - provider windows and live
  outages. These are *not* board-scoped: a carrier's window matters to whoever
  is scheduling work no matter which board they look at, so the board filter
  deliberately leaves them in place.
- **change sets** (#582) planned for a time, next to the maintenance windows
  they should not run into. The board filter leaves them in place too.
- **deliveries** on their way or being prepared, on their expected day -
  read through the reader's delivery grants, and left out by a board filter.

Everything is read through the same querysets the list endpoints use, so tenant
scoping and RBAC row constraints apply unchanged: the calendar can only ever
show you what the board would have.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from django.db.models import Q
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from api.views import _get_active_tenant
from auth_api import rbac
from auth_api.people_scope import current as people_now

from .models import Milestone, PlannedChangeState, Task

#: A calendar year view asks for 12 months at once; anything beyond two years is
#: a mistake or a scrape, and the answer would be unusable either way.
MAX_SPAN_DAYS = 800


def _parse(value: str | None, field: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({field: "Expected YYYY-MM-DD."}) from None


def _window(params) -> tuple[date, date]:
    """The requested range, defaulting to the current month."""
    start = _parse(params.get("start"), "start")
    end = _parse(params.get("end"), "end")
    if start is None or end is None:
        raise ValidationError(
            {"start": "Both start and end are required (YYYY-MM-DD)."}
        )
    if end < start:
        raise ValidationError({"end": "End is before start."})
    if (end - start).days > MAX_SPAN_DAYS:
        raise ValidationError(
            {"end": f"Range is longer than {MAX_SPAN_DAYS} days."}
        )
    return start, end


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def calendar(request):
    """``?start=&end=[&board=]`` - everything scheduled inside a date window."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    if not may_open(request.user, tenant):
        raise PermissionDenied("Nothing on the calendar is for you to see.")

    start, end = _window(request.query_params)
    board = request.query_params.get("board")
    return Response(calendar_payload(request, start, end, board))


def calendar_payload(request, start: date, end: date, board=None) -> dict:
    """The calendar's data for one window - shared by the JSON view and the
    iCal feed, so both see exactly the same scoped rows."""
    # Reuse the list viewsets' own querysets so row constraints, site scoping
    # and tenant filtering are applied exactly once, in one place.
    from .viewsets import MilestoneViewSet, PlannedChangeViewSet, TaskViewSet

    def scoped(viewset_cls):
        viewset = viewset_cls()
        viewset.request = request
        viewset.format_kwarg = None
        viewset.action = "list"
        return viewset.get_queryset()

    tasks = scoped(TaskViewSet).filter(
        # A task is in the window when its span overlaps it. A task dated on one
        # end only is a point in time, which the same test covers.
        Q(start_date__lte=end, due_date__gte=start)
        | Q(start_date__isnull=True, due_date__range=(start, end))
        | Q(due_date__isnull=True, start_date__range=(start, end))
    )
    milestones = scoped(MilestoneViewSet).filter(due_date__range=(start, end))
    changes = (
        scoped(PlannedChangeViewSet)
        .filter(state=PlannedChangeState.PLANNED)
        .select_related("task")
    )
    if board:
        tasks = tasks.filter(board_id=board)
        milestones = milestones.filter(board_id=board)
        changes = changes.filter(task__board_id=board)

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "tasks": [_task_entry(t) for t in tasks.distinct()],
        "milestones": [_milestone_entry(m) for m in milestones],
        "changes": _change_entries(changes, start, end),
        "events": _event_entries(request, start, end),
        "change_sets": _change_set_entries(request, start, end),
        "deliveries": [] if board else _delivery_entries(request, start, end),
    }


def _task_entry(task: Task) -> dict:
    return {
        "id": str(task.id),
        "board": str(task.board_id),
        "board_name": task.board.name,
        "title": task.title,
        "status_name": task.status.name if task.status_id else "",
        "status_color": task.status.color if task.status_id else "",
        "semantic_group": task.status.semantic_group if task.status_id else "",
        "priority": task.priority,
        "start_date": task.start_date.isoformat() if task.start_date else None,
        "start_time": task.start_time.isoformat("minutes") if task.start_time else None,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "due_time": task.due_time.isoformat("minutes") if task.due_time else None,
        "milestone": str(task.milestone_id) if task.milestone_id else None,
        "assignees": [people_now().username(u) for u in task.assignees.all()],
    }


def _milestone_entry(milestone: Milestone) -> dict:
    return {
        "id": str(milestone.id),
        "board": str(milestone.board_id),
        "board_name": milestone.board.name,
        "name": milestone.name,
        "color": milestone.color,
        "due_date": milestone.due_date.isoformat() if milestone.due_date else None,
    }


def _change_entries(queryset, start: date, end: date) -> list[dict]:
    """Planned changes land on their effective date, which is the change's own
    ``planned_for`` or - when it has none - the task's due date. That fallback
    is a Python property rather than a column, so the window is applied here on
    a deliberately narrow pre-filter."""
    horizon = (start - timedelta(days=1), end + timedelta(days=1))
    candidates = queryset.filter(
        Q(planned_for__range=horizon)
        | Q(planned_for__isnull=True, task__due_date__range=horizon)
    )
    out = []
    for change in candidates:
        effective = change.effective_date
        if effective is None or not (start <= effective <= end):
            continue
        out.append(
            {
                "id": str(change.id),
                "task": str(change.task_id) if change.task_id else None,
                "task_title": change.task.title if change.task_id else "",
                "board": str(change.task.board_id) if change.task_id else None,
                "title": change.label,
                "kind": change.kind,
                "object_type": change.object_type,
                "object_id": str(change.object_id) if change.object_id else None,
                "fields": [d.get("label") or d.get("field") for d in change.display or []],
                "effective_date": effective.isoformat(),
            }
        )
    return out


def _delivery_entries(request, start: date, end: date) -> list[dict]:
    """Open deliveries expected inside the window, by the reader's grants."""
    from deliveries.access import visible_deliveries
    from deliveries.models import Delivery

    tenant = _get_active_tenant(request)
    if tenant is None or not rbac.has_action(request.user, tenant, "delivery", "view"):
        return []
    rows = (
        visible_deliveries(request.user, tenant)
        .filter(state__in=Delivery.OPEN_STATES, expected_on__range=(start, end))
        .select_related("origin", "destination")
        .order_by("expected_on", "numid")
    )
    return [
        {
            "id": str(d.id),
            "numid": d.numid,
            "title": str(d),
            "state": d.state,
            "state_label": d.get_state_display(),
            "from_name": d.from_name,
            "to_name": d.to_name,
            "expected_on": d.expected_on.isoformat(),
        }
        for d in rows
    ]


def _change_set_entries(request, start: date, end: date) -> list[dict]:
    """Change sets planned for a time in the window, shaped like the events.

    Whoever may see a set finds it here in any state but closed. The people it
    concerns (``planning.affected``) find it once it is approved, also without
    that right: then ``readable`` is false, and its name, time, sites and
    expected impact are all there is."""
    from api.drawing_pdf import reader_zone

    from . import affected
    from .change_set_access import SLUG, fence
    from .models import ChangeSet, ChangeSetState

    user, tenant = request.user, _get_active_tenant(request)
    if tenant is None:
        return []
    zone = reader_zone(user, tenant)
    # A day either side: whose day it is depends on the reader's zone.
    planned = ChangeSet.objects.filter(
        tenant=tenant, planned_from__date__lte=end + timedelta(days=1),
        planned_to__date__gte=start - timedelta(days=1),
    ).exclude(state=ChangeSetState.CLOSED).select_related("tenant").order_by("planned_from")
    mine = set(fence(planned, user, tenant).values_list("pk", flat=True)) if rbac.has_action(
        user, tenant, SLUG, "view") else set()
    known = (ChangeSetState.APPROVED, ChangeSetState.MERGED)
    out = []
    for cs in planned:
        begins, ends = cs.planned_from.astimezone(zone), cs.planned_to.astimezone(zone)
        if begins.date() > end or ends.date() < start:
            continue
        if cs.pk not in mine and not (
                cs.state in known and affected.concerns(user, tenant, cs)):
            continue
        sites, shared = affected.where(cs)
        out.append({
            "id": str(cs.id), "key": str(cs.id), "kind": "change_set", "name": cs.name,
            "status_name": cs.get_state_display(), "status_color": "", "provider_name": "",
            "starts_at": begins.isoformat(), "ends_at": ends.isoformat(),
            "etr": None, "is_open": cs.state != ChangeSetState.MERGED, "impact_count": 0,
            "recurrence_summary": "", "readable": cs.pk in mine,
            "approved": cs.state in known, "impact": cs.impact,
            "sites": affected.site_names(user, tenant, sites), "shared": shared,
        })
    return out


def may_open(user, tenant) -> bool:
    """Anybody who has something on the calendar: tasks, change sets, or the
    changes at the sites they look after. Each part checks its own right."""
    from .models import ChangeSet

    return any(rbac.has_action(user, tenant, slug, action) for slug, action in (
        ("task", "view"), ("changeset", "view"), ("plannedchange", "view"),
        ("device", "change"))) or (
        ChangeSet.objects.filter(tenant=tenant).filter(
            Q(tell_users=user) | Q(tell_groups__in=user.groups.values("pk"))).exists())


def _event_entries(request, start: date, end: date) -> list[dict]:
    """Maintenance/outage windows overlapping the window - read through the
    maintenance viewset's queryset so its tenant scoping applies unchanged."""
    from monitoring.maintenance_api import MaintenanceEventViewSet

    viewset = MaintenanceEventViewSet()
    viewset.request = request
    viewset.format_kwarg = None
    viewset.action = "list"
    events = viewset.get_queryset().filter(
        Q(starts_at__date__lte=end)
        & (Q(ends_at__date__gte=start) | Q(ends_at__isnull=True))
    )
    # A recurring event is one row; the calendar shows each occurrence in
    # the window (a day either side, so a night that crosses an edge shows).
    lo = datetime.combine(start - timedelta(days=1), time(0), tzinfo=UTC)
    hi = datetime.combine(end + timedelta(days=2), time(0), tzinfo=UTC)
    out = []
    for e in events:
        base = {
            "id": str(e.id),
            "kind": e.kind,
            "status_name": e.status.name,
            "status_color": e.status.color,
            "name": e.name,
            "provider_name": e.provider.name if e.provider_id else "",
            "etr": e.etr.isoformat() if e.etr else None,
            "is_open": e.is_open,
            "impact_count": e.impacts.count(),
            "recurrence_summary": "",
        }
        rule = e.rule
        if rule is None:
            out.append({
                **base, "key": str(e.id),
                "starts_at": e.starts_at.isoformat(),
                "ends_at": e.ends_at.isoformat() if e.ends_at else None,
            })
            continue
        base["recurrence_summary"] = rule.summary()
        for s, t in rule.between(lo, hi):
            out.append({
                **base, "key": f"{e.id}:{s.isoformat()}",
                "starts_at": s.isoformat(), "ends_at": t.isoformat(),
            })
    return out
