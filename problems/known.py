"""Which open problems a person may know of, and as what.

The setting *Who sees that a problem is reported* is kept here and nowhere else.
Somebody who may not know of a problem, but reported it too, sees their own
report as if it were the only one: with its own number and time, and "taken" only
when that came after it. Every answer about an object goes through
:func:`open_problems`, so none of them can say more than another.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .access import problems_of
from .kinds import KINDS
from .models import ALL, SOME, Problem, ProblemReport, ProblemRule, ProblemSettings


@dataclass
class Known:
    """An open problem as one person knows it."""

    problem: Problem
    #: This person's own reports, oldest first; those that work again left out.
    mine: list
    #: May know of the problem itself.
    full: bool
    reports: int

    @property
    def id(self):
        return self.problem.pk if self.full else self.mine[0].pk

    @property
    def number(self) -> int:
        return self.problem.number if self.full else self.mine[0].number

    @property
    def since(self):
        return self.problem.created_at if self.full else self.mine[0].created_at

    @property
    def team_name(self) -> str:
        return self.problem.team_name if self.full else self.mine[0].team_name

    def _told(self, at) -> bool:
        return at is not None and (self.full or at >= self.mine[0].created_at)

    @property
    def state(self) -> str:
        p = self.problem
        return "taken" if p.status == p.TAKEN and self._told(p.taken_at) else "reported"

    @property
    def message(self) -> str:
        return self.problem.public_message if self._told(self.problem.message_at) else ""

    @property
    def joined(self) -> bool:
        """This person added to a report of somebody else."""
        return self.full and bool(self.mine) and self.mine[0].number != self.problem.number


def _shown_rules(request, tenant, ids) -> set:
    """Of these rules, those whose problems this person may know of. A rule that
    is gone may have hidden its problems, so None is never one of them."""
    default = ProblemSettings.of(tenant)
    rules = {r.pk: r for r in ProblemRule.objects.filter(
        pk__in=set(ids) - {None}).only("pk", "visible")}
    how = {pk: r.visible or default.visible for pk, r in rules.items()}
    out = {pk for pk, said in how.items() if said == ALL}
    if SOME in how.values():
        mine = set(request.user.groups.values_list("pk", flat=True))
        chosen: dict = defaultdict(set)
        own = [r.pk for r in rules.values() if r.visible == SOME]
        for rule, group in ProblemRule.visible_groups.through.objects.filter(
                problemrule__in=own).values_list("problemrule", "group"):
            chosen[rule].add(group)
        shared = set(default.visible_groups.values_list("pk", flat=True)) if (
            not default._state.adding and default.visible == SOME) else set()
        for pk, rule in rules.items():
            if how[pk] == SOME and (chosen[pk] if rule.visible == SOME else shared) & mine:
                out.add(pk)
    return out


class _Sight:
    """What this person may know of some reports. Their right on the problem
    says it, or else two rules: that of the problem, and that of the object of
    the report. So a merge shows nothing to somebody who didn't know of it."""

    def __init__(self, request, tenant, rows):
        problems = {r.problem_id for r in rows}
        self.by_right = set(problems_of(request, tenant).filter(
            pk__in=problems).values_list("pk", flat=True)) if problems else set()
        rest = [r for r in rows if r.problem_id not in self.by_right]
        self.rules = _shown_rules(
            request, tenant, {x for r in rest for x in (r.rule_id, r.problem.rule_id)}
        ) if rest else set()

    def of(self, r) -> bool:
        return r.problem_id in self.by_right or (
            r.rule_id in self.rules and r.problem.rule_id in self.rules)


def knows(request, tenant, problem) -> bool:
    """Whether this person may know of ``problem``, on its own object."""
    rows = list(problem.reports.filter(
        object_type=problem.object_type, object_id=problem.object_id).select_related("problem"))
    sight = _Sight(request, tenant, rows)
    return any(sight.of(r) for r in rows)


def _entries(request, tenant, rows) -> dict:
    """``{object id: [Known]}``, newest first, from reports of one kind."""
    problems = {r.problem_id: r.problem for r in rows}
    sight = _Sight(request, tenant, rows)
    by_object: dict = defaultdict(lambda: defaultdict(list))
    for r in sorted(rows, key=lambda r: (r.created_at, r.number)):
        by_object[r.object_id][r.problem_id].append(r)
    out = {}
    for pk, found in by_object.items():
        known = []
        for problem, reports in found.items():
            mine = [r for r in reports if r.reporter_id == request.user.pk and r.works_at is None]
            seen = [r for r in reports if sight.of(r)]
            if seen:
                known.append(Known(problems[problem], mine, True, len({*seen, *mine})))
            elif mine:
                known.append(Known(problems[problem], mine, False, len(mine)))
        if known:
            out[pk] = sorted(known, key=lambda k: (k.since, k.number), reverse=True)
    return out


def open_problems(request, tenant, slug: str, ids=None) -> dict:
    """``{object id: [Known]}`` for the objects of a kind. The caller has seen to
    it that this person may view the objects."""
    rows = ProblemReport.objects.filter(
        tenant=tenant, object_type=slug, problem__status__in=Problem.OPEN)
    if ids is not None:
        rows = rows.filter(object_id__in=ids)
    return _entries(request, tenant, list(
        rows.select_related("problem").defer("text", "problem__solved_text")))


def _hosts(request, tenant, installs) -> list:
    """``(application, kind, host id)`` of installs this person may view."""
    from auth_api import rbac

    rows = rbac.restrict_queryset(
        installs, request.user, tenant, "installedsoftware", "view").values_list(
        "application", "device", "virtual_machine")
    return [(app, "device" if device else "virtualmachine", device or vm)
            for app, device, vm in rows]


def _on_hosts(request, tenant, hosts) -> dict:
    """``{(kind, host id): [Known]}`` for the hosts this person may view."""
    out = {}
    for slug in ("device", "virtualmachine"):
        ids = {pk for _app, kind, pk in hosts if kind == slug}
        if ids:
            seen = set(KINDS[slug].seen(request.user, tenant).filter(pk__in=ids)
                       .values_list("pk", flat=True))
            for pk, known in open_problems(request, tenant, slug, seen).items():
                out[slug, pk] = known
    return out


def of_application(request, tenant, pk) -> list:
    """``(Known, kind, host id)`` for the open problems of what it runs on."""
    from api.models import InstalledSoftware

    hosts = _hosts(request, tenant, InstalledSoftware.objects.filter(tenant=tenant, application=pk))
    found = _on_hosts(request, tenant, hosts)
    return [(k, slug, host) for (slug, host), known in found.items() for k in known]


def of_applications(request, tenant) -> dict:
    """``{application id: [Known]}`` for all that run on something with one."""
    from django.db.models import Q

    from api.models import InstalledSoftware

    reports = ProblemReport.objects.filter(tenant=tenant, problem__status__in=Problem.OPEN)
    on = {slug: set(reports.filter(object_type=slug).values_list("object_id", flat=True))
          for slug in ("device", "virtualmachine")}
    if not any(on.values()):
        return {}
    hosts = _hosts(request, tenant, InstalledSoftware.objects.filter(tenant=tenant).filter(
        Q(device__in=on["device"]) | Q(virtual_machine__in=on["virtualmachine"])))
    found, out = _on_hosts(request, tenant, hosts), defaultdict(list)
    for app, slug, host in hosts:
        out[app] += found.get((slug, host), [])
    return out
