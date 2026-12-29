"""The problems an object had before, on its own page.

What was at fault, what was suspected and what was only mentioned are told apart,
or one harmless mention would give a piece of software a bad name.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from django.db.models import Case, IntegerField, Q, Value, When

from api.pagination import StandardResultsSetPagination

from . import access
from .kinds import KINDS, live_names
from .models import Problem, ProblemPart
from .parts import HOSTS, Sight

AT_FAULT, REPORTED, SUSPECTED, MENTIONED = "at_fault", "reported", "suspected", "mentioned"
_ORDER = (AT_FAULT, REPORTED, SUSPECTED, MENTIONED)
#: Of one object, the newest.
MOST = 5000


def _as(row) -> str:
    return AT_FAULT if row.at_fault else SUSPECTED if row.suspected else MENTIONED


def _on(user, tenant, kind, obj) -> Q:
    """The problems reported on the object itself, or on a device of the type."""
    if kind.slug in KINDS:
        return Q(object_type=kind.slug, object_id=obj.pk)
    if kind.slug == "devicetype":
        return Q(object_type="device", object_id__in=KINDS["device"].seen(user, tenant).filter(
            device_type=obj.pk).values("pk"))
    return Q(pk__in=[])


def answer(request, tenant, kind, obj, version: str):
    problems = access.problems_of(request, tenant).exclude(
        status__in=[Problem.NOT_A_PROBLEM, Problem.DUPLICATE])
    named = Q(object_type=kind.slug, object_id=obj.pk) | Q(of_type=kind.slug, of_id=obj.pk)
    if kind.slug in HOSTS:
        named |= Q(host_type=kind.slug, host_id=obj.pk)
    rows = list(ProblemPart.objects.filter(named, problem__in=problems.values("pk")).filter(
        Q(noted=True) | Q(suspected=True) | Q(at_fault=True)
    ).select_related("problem").order_by("-created_at")[:MOST])
    # Named as something this person may not view: it isn't said that it is here.
    sight, how, versions = Sight(request.user, tenant, rows), defaultdict(set), defaultdict(set)
    for r in rows:
        if sight.sees(r):
            how[r.problem_id].add(_as(r))
            if kind.slug not in HOSTS and (said := sight.version(r)):
                versions[r.problem_id].add(said)
    reported = _on(request.user, tenant, kind, obj)
    counts = Counter(v for found in versions.values() for v in found)
    if version:
        how = {pk: v for pk, v in how.items() if version in versions[pk]}
        found = problems.filter(pk__in=list(how))
    else:
        found = problems.filter(Q(pk__in=list(how)) | reported)
    found = found.annotate(over=Case(
        When(status__in=Problem.OPEN, then=Value(0)), default=Value(1),
        output_field=IntegerField())).order_by("over", "-created_at", "pk")
    pages = StandardResultsSetPagination()
    page = pages.paginate_queryset(found, request)
    for pk in Problem.objects.filter(reported, pk__in=[p.pk for p in page]).values_list(
            "pk", flat=True):
        how[pk].add(REPORTED)
    out = pages.get_paginated_response(_rows(request.user, tenant, page, how, versions))
    out.data["versions"] = [{"version": v, "count": n} for v, n in sorted(counts.items())]
    return out


def _rows(user, tenant, page, how, versions) -> list[dict]:
    names = live_names((p.object_type, p.object_id) for p in page)
    sight = Sight(user, tenant, ProblemPart.objects.filter(
        problem__in=[p.pk for p in page], at_fault=True).select_related("problem"))
    views, blamed, hidden = sight.views(), defaultdict(list), Counter()
    for r in sight.rows.values():
        if str(r.pk) in views:
            blamed[r.problem_id].append(views[str(r.pk)])
        else:
            hidden[r.problem_id] += 1
    out = []
    for p in page:
        name = names.get((p.object_type, p.object_id))
        out.append({
            "id": str(p.pk), "number": p.code, "status": p.status, "created_at": p.created_at,
            "solved_at": p.solved_at, "solved_text": p.solved_text,
            "object": {"object_type": p.object_type,
                       "id": str(p.object_id) if name is not None else None,
                       "name": name if name is not None else p.object_name},
            "named_as": next(w for w in _ORDER if w in how[p.pk]),
            "versions": sorted(versions.get(p.pk, ())),
            "at_fault": blamed[p.pk], "at_fault_hidden": hidden[p.pk],
        })
    return out
