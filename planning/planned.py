"""Everything planned, in one list (docs/features/planning.md#planned).

``GET /api/planning/planned/`` answers "what happens next, and what is late?"
across four kinds, one list by date, late first:

* **change** - open planned changes, on the day they are planned for (else
  their task's due date),
* **delivery** - deliveries being prepared or on their way, on their
  expected day,
* **maintenance** - maintenance and outage windows not over yet, on the
  day they start,
* **task** - open tasks with a date, on their due date (else start date);
  for one object, its undated open tasks too, last.

Each kind is read through the reader's own grants on it, as its own list
would, so a row is shown only to who may view it. The list follows the
working site (rows at it, and rows with no site); ``?site=`` asks for one
site, ``?object_type=&object_id=`` for one object.

Paged on the server: one UNION query orders and cuts the page, then each
kind on the page is read once, so the query count does not grow with the
rows.

Parameters: ``kind`` (comma list), ``site``, ``object_type`` + ``object_id``,
``person`` (a user id or ``me``), ``start`` / ``end`` (YYYY-MM-DD),
``undated=1`` (with ``person``: their open tasks without a date too),
``late=1``, ``page``, ``page_size`` (at most 200).
"""

from __future__ import annotations

import uuid
from datetime import date

from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Count,
    DateField,
    Exists,
    F,
    OuterRef,
    Q,
    Value,
    When,
)
from django.db.models.functions import Cast, Coalesce, TruncDate
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from api.views import _get_active_tenant
from auth_api import rbac, working_site
from auth_api.people_scope import current as people_now

from .models import PlannedChange, PlannedChangeState, Task, TaskLink

KINDS = ("change", "delivery", "maintenance", "task")
CLOSED_GROUPS = ("completed", "cancelled")
MAX_PAGE = 200
DEFAULT_PAGE = 50
#: The kinds an object's own Planning tab can hold, by its type.
_OBJECT_KINDS_DELIVERY = {"api.device": "device", "api.inventoryitem": "part"}


def _date(value, field):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({field: "Expected YYYY-MM-DD."}) from None


def _uuid(value, field):
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        raise ValidationError({field: "Not an id."}) from None


class _Ask:
    """The parsed question."""

    def __init__(self, request, params=None):
        p = request.query_params if params is None else params
        raw = [k.strip() for k in (p.get("kind") or "").split(",") if k.strip()]
        bad = [k for k in raw if k not in KINDS]
        if bad:
            raise ValidationError({"kind": f"Unknown kind: {', '.join(bad)}."})
        self.kinds = tuple(raw) or KINDS
        self.site = _uuid(p["site"], "site") if p.get("site") else None
        self.object_type = None
        self.object_id = None
        if p.get("object_type") or p.get("object_id"):
            from auth_api.object_types import label_for

            self.object_type = label_for(p.get("object_type") or "")
            if self.object_type is None:
                raise ValidationError({"object_type": "Unknown object type."})
            self.object_id = _uuid(p.get("object_id"), "object_id")
        person = p.get("person")
        if person == "me":
            self.person = request.user.pk
        elif person:
            try:
                self.person = int(person)
            except ValueError:
                raise ValidationError({"person": "A user id or me."}) from None
            if not people_now().sees(self.person):
                self.person = 0  # nobody's: the same answer as an unknown id
        else:
            self.person = None
        self.start = _date(p.get("start"), "start")
        self.end = _date(p.get("end"), "end")
        if self.start and self.end and self.end < self.start:
            raise ValidationError({"end": "End is before start."})
        self.undated = self.person is not None and p.get("undated") in ("1", "true")
        self.late_only = p.get("late") in ("1", "true")
        try:
            self.page = max(1, int(p.get("page") or 1))
            self.page_size = min(MAX_PAGE, max(1, int(p.get("page_size") or DEFAULT_PAGE)))
        except ValueError:
            raise ValidationError({"page": "Not a number."}) from None
        # The working site, unless the question names a site or an object.
        named = self.site is not None or self.object_id is not None
        self.working = None if named else working_site.active_site(request, whole=False)
        self.today = timezone.localdate()


# ─── One queryset per kind, already cut to what the reader may view ─────────


def _window(qs, ask, field):
    if ask.start:
        qs = qs.filter(**{f"{field}__gte": ask.start})
    if ask.end:
        qs = qs.filter(**{f"{field}__lte": ask.end})
    return qs


def _changes(request, tenant, ask):
    from audit.api import scope_generic_links

    from .access import fence

    user = request.user
    if not rbac.has_action(user, tenant, "plannedchange", "view"):
        return None
    qs = PlannedChange.objects.filter(tenant=tenant, state=PlannedChangeState.PLANNED)
    qs = rbac.restrict_queryset(qs, user, tenant, "plannedchange", "view")
    qs = fence(qs, user, tenant)
    qs = scope_generic_links(request, qs, keep_unlinked=True)
    site = ask.site or (ask.working.pk if ask.working else None)
    if site is not None:
        # A link between sites is a row of both: the far site accepts it.
        q = Q(object_site_id=site) | Q(far_site_id=site)
        if ask.working is not None:
            q |= Q(object_site_id__isnull=True)
        qs = qs.filter(q)
    if ask.object_id is not None:
        qs = qs.filter(object_type=ask.object_type, object_id=ask.object_id)
    if ask.person is not None:
        qs = qs.filter(
            Q(responsible_id=ask.person)
            | Q(
                responsible__isnull=True,
                task_id__in=Task.assignees.through.objects.filter(user_id=ask.person).values(
                    "task_id"
                ),
            )
        )
    qs = qs.annotate(p_date=Coalesce("planned_for", "task__due_date", output_field=DateField()))
    qs = _window(qs, ask, "p_date")
    return qs.annotate(
        p_kind=Value("change", output_field=CharField()),
        p_late=Case(
            When(p_date__lt=ask.today, then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        ),
    )


def _tasks(request, tenant, ask):
    user = request.user
    if not rbac.has_action(user, tenant, "task", "view"):
        return None
    qs = Task.objects.filter(tenant=tenant).exclude(status__semantic_group__in=CLOSED_GROUPS)
    qs = rbac.restrict_queryset(qs, user, tenant, "task", "view")
    if ask.object_id is None and not ask.undated:
        # Dated tasks only, except on an object's own Planning tab and a
        # person's page.
        qs = qs.filter(Q(due_date__isnull=False) | Q(start_date__isnull=False))
    site = ask.site or (ask.working.pk if ask.working else None)
    if site is not None:
        at = Exists(TaskLink.objects.filter(task=OuterRef("pk"), object_site_id=site))
        if ask.working is not None:
            elsewhere = Exists(
                TaskLink.objects.filter(task=OuterRef("pk"), object_site_id__isnull=False)
            )
            qs = qs.filter(at | ~elsewhere)
        else:
            qs = qs.filter(at)
    if ask.object_id is not None:
        qs = qs.filter(
            Exists(
                TaskLink.objects.filter(
                    task=OuterRef("pk"), object_type=ask.object_type, object_id=ask.object_id
                )
            )
        )
    if ask.person is not None:
        qs = qs.filter(
            Exists(
                Task.assignees.through.objects.filter(task_id=OuterRef("pk"), user_id=ask.person)
            )
        )
    qs = qs.annotate(p_date=Coalesce("due_date", "start_date", output_field=DateField()))
    qs = _window(qs, ask, "p_date")
    return qs.annotate(
        p_kind=Value("task", output_field=CharField()),
        p_late=Case(
            When(due_date__lt=ask.today, then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        ),
    )


def _deliveries(request, tenant, ask):
    from deliveries.access import visible_deliveries
    from deliveries.models import Delivery, DeliveryItem

    user = request.user
    if not rbac.has_action(user, tenant, "delivery", "view"):
        return None
    qs = visible_deliveries(user, tenant).filter(state__in=Delivery.OPEN_STATES)
    site = ask.site or (ask.working.pk if ask.working else None)
    if site is not None:
        qs = qs.filter(Q(origin_id=site) | Q(destination_id=site))
    if ask.object_id is not None:
        field = _OBJECT_KINDS_DELIVERY.get(ask.object_type)
        if ask.object_type == "api.site":
            qs = qs.filter(Q(origin_id=ask.object_id) | Q(destination_id=ask.object_id))
        elif field is None:
            return None
        else:
            qs = qs.filter(
                Exists(
                    DeliveryItem.objects.filter(
                        delivery=OuterRef("pk"),
                        state__in=DeliveryItem.OPEN_STATES,
                        **{f"{field}_id": ask.object_id},
                    )
                )
            )
    if ask.person is not None:
        qs = qs.filter(responsible_id=ask.person)
    qs = qs.annotate(p_date=F("expected_on"))
    qs = _window(qs, ask, "p_date")
    return qs.annotate(
        p_kind=Value("delivery", output_field=CharField()),
        p_late=Case(
            When(state__in=Delivery.UNDER_WAY, expected_on__lt=ask.today, then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        ),
    )


def _maintenance(request, tenant, ask):
    from monitoring.models import EventImpact, MaintenanceEvent

    user = request.user
    if ask.person is not None:
        return None  # a window has no person
    if not rbac.has_action(user, tenant, "maintenanceevent", "view"):
        return None
    now = timezone.now()
    qs = MaintenanceEvent.objects.filter(tenant=tenant, status__is_closed=False).filter(
        Q(ends_at__isnull=True) | Q(ends_at__gte=now)
    )
    qs = rbac.restrict_queryset(qs, user, tenant, "maintenanceevent", "view")
    site = ask.site or (ask.working.pk if ask.working else None)
    if site is not None:
        at = Exists(EventImpact.objects.filter(event=OuterRef("pk"), object_site_id=site))
        if ask.working is not None:
            elsewhere = Exists(
                EventImpact.objects.filter(event=OuterRef("pk"), object_site_id__isnull=False)
            )
            qs = qs.filter(at | ~elsewhere)
        else:
            qs = qs.filter(at)
    if ask.object_id is not None:
        qs = qs.filter(
            Exists(
                EventImpact.objects.filter(
                    event=OuterRef("pk"), object_type=ask.object_type, object_id=ask.object_id
                )
            )
        )
    qs = qs.annotate(p_date=TruncDate("starts_at"))
    qs = _window(qs, ask, "p_date")
    return qs.annotate(
        p_kind=Value("maintenance", output_field=CharField()),
        p_late=Value(False, output_field=BooleanField()),
    )


READERS = {
    "change": _changes,
    "delivery": _deliveries,
    "maintenance": _maintenance,
    "task": _tasks,
}

_COLUMNS = ("p_kind", "p_id", "p_date", "p_late")


def _union(parts):
    shaped = [
        qs.annotate(p_id=Cast("pk", output_field=CharField())).order_by().values(*_COLUMNS)
        for qs in parts
    ]
    if not shaped:
        return None
    first, *rest = shaped
    return first.union(*rest, all=True) if rest else first


# ─── Rows ─────────────────────────────────────────────────────────────────────


def _person(u) -> dict | None:
    return people_now().person(u)


def _site_names(ids) -> dict:
    from api.models import Site

    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {
        s.pk: {"id": str(s.pk), "name": s.name}
        for s in Site.objects.filter(pk__in=ids).only("id", "name")
    }


def _object_names(changes) -> dict:
    """``(label, id) -> name`` for the changes' objects: one query a type."""
    from .planned_changes import model_for_label

    by_type: dict[str, set] = {}
    for pc in changes:
        if pc.object_id:
            by_type.setdefault(pc.object_type, set()).add(pc.object_id)
    out = {}
    for label, ids in by_type.items():
        model = model_for_label(label)
        if model is None:
            continue
        for obj in model._default_manager.filter(pk__in=ids):
            out[(label, obj.pk)] = str(obj)
    return out


def _change_rows(ids, base, user=None):
    from .site_links import link_info

    rows = {}
    changes = list(
        PlannedChange.objects.filter(pk__in=ids).select_related(
            "task", "task__board", "responsible"
        )
    )
    names = _object_names(changes)
    sites = _site_names(pc.object_site_id for pc in changes)
    for pc in changes:
        rows[str(pc.pk)] = {
            **base[str(pc.pk)],
            "title": pc.label,
            "state": {"name": "Planned", "color": ""},
            "site": sites.get(pc.object_site_id),
            "person": _person(pc.responsible),
            "change": {
                "kind": pc.kind,
                "object_type": pc.object_type,
                "object_id": str(pc.object_id) if pc.object_id else None,
                "object_name": names.get((pc.object_type, pc.object_id), ""),
                "display": pc.display,
                "task": str(pc.task_id) if pc.task_id else None,
                "task_title": pc.task.title if pc.task_id else "",
                "board": str(pc.task.board_id) if pc.task_id else None,
                "note": pc.note,
                "link": link_info(pc, user) if user is not None else None,
            },
        }
    return rows


def _task_rows(ids, base):
    rows = {}
    tasks = (
        Task.objects.filter(pk__in=ids)
        .select_related("board", "status")
        .prefetch_related("assignees")
    )
    for t in tasks:
        people = list(t.assignees.all())
        rows[str(t.pk)] = {
            **base[str(t.pk)],
            "title": t.title,
            "state": {"name": t.status.name, "color": t.status.color},
            "site": None,
            "person": _person(people[0]) if len(people) == 1 else None,
            "task": {
                "board": str(t.board_id),
                "board_name": t.board.name,
                "priority": t.priority,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "assignees": [people_now().username(u) for u in people],
            },
        }
    return rows


def _delivery_rows(ids, base):
    from deliveries.models import Delivery

    rows = {}
    for d in Delivery.objects.filter(pk__in=ids).select_related(
        "origin", "destination", "responsible"
    ):
        site = d.destination or d.origin
        rows[str(d.pk)] = {
            **base[str(d.pk)],
            "title": str(d),
            "state": {"name": d.get_state_display(), "color": ""},
            "site": {"id": str(site.pk), "name": site.name} if site else None,
            "person": _person(d.responsible),
            "delivery": {
                "numid": d.numid,
                "state": d.state,
                "from_name": d.from_name,
                "to_name": d.to_name,
            },
        }
    return rows


def _maintenance_rows(ids, base):
    from monitoring.models import MaintenanceEvent

    rows = {}
    for e in (
        MaintenanceEvent.objects.filter(pk__in=ids)
        .select_related("status", "provider")
        .annotate(n_impacts=Count("impacts"))
    ):
        rows[str(e.pk)] = {
            **base[str(e.pk)],
            "title": e.name,
            "state": {"name": e.status.name, "color": e.status.color},
            "site": None,
            "person": None,
            "maintenance": {
                "kind": e.kind,
                "provider_name": e.provider.name if e.provider_id else "",
                "starts_at": e.starts_at.isoformat(),
                "ends_at": e.ends_at.isoformat() if e.ends_at else None,
                "impact_count": e.n_impacts,
            },
        }
    return rows


HYDRATE = {
    "change": _change_rows,
    "delivery": _delivery_rows,
    "maintenance": _maintenance_rows,
    "task": _task_rows,
}


def person_counts(request, tenant, user_id) -> dict:
    """``{kind: {"count", "late"}}`` of what is open for one person, for the
    kinds the reader may view: the numbers of the list ``?person=`` shows."""
    ask = _Ask(request, {"person": str(user_id), "undated": "1"})
    out = {}
    for kind in ("task", "change", "delivery"):
        qs = READERS[kind](request, tenant, ask)
        if qs is not None:
            out[kind] = {"count": qs.count(), "late": qs.filter(p_late=True).count()}
    return out


def planned_rows(request, tenant, ask) -> dict:
    """The page, its total, how many are late, and a count per kind (for
    the kind filter: over every kind, whatever ``kind`` asks for)."""
    parts = {}
    for kind in KINDS:
        qs = READERS[kind](request, tenant, ask)
        if qs is not None:
            parts[kind] = qs.filter(p_late=True) if ask.late_only else qs
    kinds = {kind: 0 for kind in KINDS}
    late = 0
    for kind, qs in parts.items():
        kinds[kind] = qs.count()
        if kind in ask.kinds and kinds[kind]:
            late += qs.filter(p_late=True).count()
    chosen = [qs for kind, qs in parts.items() if kind in ask.kinds]
    count = sum(kinds[k] for k in parts if k in ask.kinds)
    union = _union(chosen) if count else None
    if union is None:
        return {
            "count": 0,
            "late": 0,
            "kinds": kinds,
            "page": ask.page,
            "page_size": ask.page_size,
            "results": [],
        }
    lo = (ask.page - 1) * ask.page_size
    page = list(
        union.order_by(
            F("p_late").desc(),
            F("p_date").asc(nulls_last=True),
            "p_kind",
            "p_id",
        )[lo : lo + ask.page_size]
    )
    by_kind: dict[str, dict] = {}
    for r in page:
        by_kind.setdefault(r["p_kind"], {})[r["p_id"]] = {
            "kind": r["p_kind"],
            "id": r["p_id"],
            "date": r["p_date"].isoformat() if r["p_date"] else None,
            "late": r["p_late"],
        }
    built: dict[tuple, dict] = {}
    for kind, base in by_kind.items():
        hydrate = HYDRATE[kind]
        rows = (_change_rows(list(base), base, request.user) if kind == "change"
                else hydrate(list(base), base))
        for pid, row in rows.items():
            built[(kind, pid)] = row
    results = [built[(r["p_kind"], r["p_id"])] for r in page if (r["p_kind"], r["p_id"]) in built]
    return {
        "count": count,
        "late": late,
        "kinds": kinds,
        "page": ask.page,
        "page_size": ask.page_size,
        "results": results,
    }


@extend_schema(
    parameters=[
        OpenApiParameter(
            "kind",
            OpenApiTypes.STR,
            description="change, delivery, maintenance, task; comma separated.",
        ),
        OpenApiParameter("site", OpenApiTypes.UUID),
        OpenApiParameter("object_type", OpenApiTypes.STR),
        OpenApiParameter("object_id", OpenApiTypes.UUID),
        OpenApiParameter("person", OpenApiTypes.STR, description="A user id or me."),
        OpenApiParameter("start", OpenApiTypes.DATE),
        OpenApiParameter("end", OpenApiTypes.DATE),
        OpenApiParameter("late", OpenApiTypes.BOOL),
        OpenApiParameter("undated", OpenApiTypes.BOOL,
                         description="With person: open tasks without a date too."),
    ],
    responses=OpenApiTypes.OBJECT,
    description="Everything planned, one list by date, late first.",
)
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def planned(request):
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    ask = _Ask(request)
    return Response(planned_rows(request, tenant, ask))
