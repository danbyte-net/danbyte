"""The change sets that are to fix a problem.

Preparing, reviewing, approving and merging are change sets' own
(:mod:`planning.change_sets`), with their own rights. Here is what a problem
adds: which sets are linked, what a reader may be told of them, and solving the
problem in the same transaction as the merge.

Neither right gives the other: who works on a problem sees of a set they can't
view only that there is one, and the other way round.
"""
from __future__ import annotations

from django.db.models import Count
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from auth_api import rbac
from planning import change_set_access as sets_access
from planning import proposing
from planning.models import ChangeSet, ChangeSetState, PlannedChange

from . import access, parts, work
from .kinds import live_names
from .models import Problem, ProblemChangeSet, ProblemEvent

E = ProblemEvent
HIDDEN = "One that you can't open"


def visible(request, tenant, action="view"):
    """The sets this person may view. An undo isn't one: it belongs to the set it
    undoes."""
    rows = ChangeSet.objects.filter(tenant=tenant, origin=None)
    return sets_access.fence(rbac.restrict_queryset(
        rows, request.user, tenant, sets_access.SLUG, action), request.user, tenant, action)


def may_make(user, tenant) -> bool:
    """Start one and work in it."""
    return all(rbac.has_action(user, tenant, sets_access.SLUG, a) for a in ("add", "change"))


def make(request, problem, actor):
    """A new set named after the problem, linked to it."""
    if not may_make(request.user, problem.tenant):
        raise PermissionDenied("You need the right to add change sets.")
    name = live_names([(problem.object_type, problem.object_id)]).get(
        (problem.object_type, problem.object_id), problem.object_name)
    name = f"{problem.code} {name}".strip()[:112]
    taken = problem.change_sets.filter(change_set__name__startswith=name).count()
    return work.link_set(problem, actor, lambda: ChangeSet.objects.create(
        tenant=problem.tenant, created_by=request.user,
        name=f"{name}, {taken + 1}" if taken else name, **proposing.stamp_of(request)))


# ─── what the page of the problem shows ──────────────────────────────────────

class Sight:
    """What one reader may be told of the sets of one problem."""

    def __init__(self, request, problem):
        self.request, self.problem = request, problem
        self.linked = [r.change_set_id for r in problem.change_sets.all()]
        ids = {*self.linked, *problem.events.exclude(change_set=None).values_list(
            "change_set", flat=True)}
        self.rows = {cs.pk: cs for cs in visible(
            request, problem.tenant).filter(pk__in=ids).defer("review")} if ids else {}

    def of_event(self, e) -> dict:
        """``{"text", "change_set"}`` of a line in the timeline."""
        cs = self.rows.get(e.change_set_id)
        return {"text": cs.name if cs else HIDDEN,
                "change_set": {"id": str(cs.pk), "name": cs.name} if cs else None}

    def view(self, may: bool) -> dict:
        """``may``: this person works on the problem."""
        user, p = self.request.user, self.problem
        shown = [self.rows[pk] for pk in self.linked if pk in self.rows]
        counts = dict(PlannedChange.in_sets.filter(change_set__in=shown).order_by().values(
            "change_set").annotate(n=Count("pk")).values_list("change_set", "n"))
        merges = rbac.has_action(user, p.tenant, sets_access.SLUG, "merge")
        may = may and p.status in work.WITH_PARTS
        return {
            "sets": [{
                "id": str(cs.pk), "name": cs.name,
                "state": "undone" if cs.undone_at else cs.state,
                "state_label": "Undone" if cs.undone_at else cs.get_state_display(),
                "changes": counts.get(cs.pk, 0),
                "can_merge": merges and cs.state in ChangeSetState.live(),
            } for cs in shown],
            "hidden": len(self.linked) - len(shown),
            "make": may and p.is_open and may_make(user, p.tenant),
            "link": may and rbac.has_action(user, p.tenant, sets_access.SLUG, "view"),
            "ask": self._ask(shown) if may and p.is_open else None,
        }

    def _ask(self, shown) -> str | None:
        """The set after whose merge the page asks whether that solved it: the
        last that went live, unless the problem was reopened since."""
        live = {cs.pk for cs in shown if cs.state == ChangeSetState.MERGED and not cs.undone_at}
        last = self.problem.events.filter(kind__in=[
            E.REOPENED, E.SET_MERGED, E.SET_LINKED]).order_by("-created_at").values_list(
            "kind", "change_set") if live else ()
        for kind, pk in last:
            if kind == E.REOPENED:
                return None
            if pk in live:
                return str(pk)
        return None


# ─── the other way round ─────────────────────────────────────────────────────

def problems_of_set(request, change_set) -> dict:
    """``{"seen": […], "hidden": n}`` for the page of the set."""
    ids = list(ProblemChangeSet.objects.filter(change_set=change_set).values_list(
        "problem", flat=True))
    if not ids:
        return {"seen": [], "hidden": 0}
    rows = list(access.problems_of(request, change_set.tenant).filter(pk__in=ids).order_by(
        "number"))
    names = live_names((p.object_type, p.object_id) for p in rows)
    return {"seen": [{
        "id": str(p.pk), "number": p.code, "status": p.status,
        "name": names.get((p.object_type, p.object_id), p.object_name),
    } for p in rows], "hidden": len(ids) - len(rows)}


def note_merged(sender, change_set, user, **_kw) -> None:
    """A set went live: the problems it is linked to say so. Solving them is a
    person's."""
    of = change_set.origin or change_set
    undone = change_set.origin_id is not None and not change_set.redo
    for problem in Problem.objects.filter(change_sets__change_set=of):
        work.note_set(problem, work.Actor(user), of, E.SET_UNDONE if undone else E.SET_MERGED)


# ─── merge and solve ─────────────────────────────────────────────────────────

class _Said(serializers.Serializer):
    problem = serializers.UUIDField()
    text = serializers.CharField(max_length=10000, allow_blank=True, required=False, default="")
    at_fault = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list, max_length=100)


def faults(user, problem, at_fault) -> dict:
    """``at_fault`` counts for the suspected parts this person may view."""
    sight = parts.sight_of(user, problem)
    seen = {pk for pk, row in sight.rows.items() if row.suspected and sight.sees(row)}
    if not set(at_fault) <= seen:
        raise work.Refused("One of the parts isn't suspected any more. Choose again.")
    return {"chosen": set(at_fault), "seen": seen}


def solving(request, change_set, said):
    """What :func:`planning.change_sets.merge` does last, or None without
    ``said``. Asked now, before anything runs, and again at the end: a merge can
    take minutes, and a refusal then undoes it."""
    if not said:
        return None
    form = _Said(data=said)
    if not form.is_valid():
        raise ValidationError({"solve": form.errors})
    said = form.validated_data

    def ready():
        problem = access.problems_of(request, change_set.tenant, "change").filter(
            pk=said["problem"], change_sets__change_set=change_set).first()
        if problem is None:
            raise work.Refused("You can't solve this problem with this change set.")
        if not problem.is_open:
            raise work.Refused("This problem is closed.")
        return problem, faults(request.user, problem, said["at_fault"])

    def solve():
        problem, fault = ready()
        work.solve(problem, work.Actor(request.user), said["text"], **fault)

    def told(does):
        def did():
            try:
                does()
            except work.Refused as err:
                raise ValidationError({"detail": f"Nothing was merged. {err}"}) from None
        return did

    told(ready)()
    return told(solve)
