"""Equipment on its way to a site (docs/features/site-overview.md).

A device or part is *planned* while its status carries the ``is_planned``
flag (``Status.is_planned``, ticked per tenant) - never by the status's name
or slug. Its ``expected_on`` says when it should arrive; a planned one whose
day has passed is *late*.
"""
from __future__ import annotations

from django.db.models import Q
from django.utils import timezone

DUE = "due"
LATE = "late"
NOT_PLANNED = "__none__"


def planned_q(path: str = "") -> Q:
    """The rows whose status says planned; ``path`` leads to the object
    (``device__``)."""
    return Q(**{f"{path}status__is_planned": True})


def installed_q(path: str = "") -> Q:
    """Every other row, one without a status included."""
    return Q(**{f"{path}status__isnull": True}) | Q(**{f"{path}status__is_planned": False})


def late_q() -> Q:
    return planned_q() & Q(expected_on__lt=timezone.localdate())


def arrival(obj) -> str | None:
    """``due``, ``late``, or None for a row that is not planned."""
    status = obj.status if obj.status_id else None
    if status is None or not status.is_planned:
        return None
    late = obj.expected_on is not None and obj.expected_on < timezone.localdate()
    return LATE if late else DUE


def buckets(request) -> dict[str, Q]:
    """The lists' ``expected_on`` facet (``api.list_table.Facet``)."""
    today = timezone.localdate()
    return {
        DUE: planned_q() & (Q(expected_on__isnull=True) | Q(expected_on__gte=today)),
        LATE: planned_q() & Q(expected_on__lt=today),
        NOT_PLANNED: installed_q(),
    }


LABELS = {DUE: "Due", LATE: "Late", NOT_PLANNED: "Not planned"}
