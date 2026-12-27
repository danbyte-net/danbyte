"""Which rule an object falls under: one, or none.

Only rules that are on. An exception takes an object out of its rule. An object
picked by hand goes before all matching; then the first rule by position wins.
All of it is one ``CASE`` in the database, so a thousand objects cost the same
queries as one.
"""
from __future__ import annotations

from collections import defaultdict

from django.contrib.postgres.expressions import ArraySubquery
from django.db.models import Case, OuterRef, Q, UUIDField, Value, When

from .kinds import KINDS, MAKERS, ROLES, SITES, TAGS, TYPES, Kind
from .models import ProblemRule, ProblemRulePick

#: The fields a rule can be limited by, as the many-to-many of the rule.
LIMITS = (SITES, ROLES, TYPES, MAKERS, TAGS)

#: The annotation with the id of the rule.
RULE = "problem_rule_id"


class Rule:
    """A rule as it is matched: the row, the ids it is limited to, its picks."""

    def __init__(self, row, ids: dict, picked: dict, excluded: dict):
        self.row, self.ids = row, ids
        self.picked, self.excluded = picked, excluded

    @property
    def pk(self):
        return self.row.pk

    def _here(self, kind: Kind) -> Q | None:
        """The rule of one site reaches that site's objects."""
        if self.row.owning_site_id is None:
            return Q()
        find = kind.fields.get(SITES)
        return find and find([self.row.owning_site_id])

    def by_hand(self, kind: Kind) -> Q | None:
        ids, here = self.picked.get(kind.slug), self._here(kind)
        return Q(pk__in=ids) & here if ids and here is not None else None

    def matching(self, kind: Kind) -> Q | None:
        here = self._here(kind)
        if kind.slug not in self.row.object_types or here is None:
            return None
        q = Q(pk__isnull=False) & here
        for name in LIMITS:
            ids = self.ids.get(name)
            if not ids and name not in self.row.limits:
                continue
            find = kind.fields.get(name)
            if not ids or find is None:
                return None
            q &= find(ids)
        if gone := self.excluded.get(kind.slug):
            q &= ~Q(pk__in=gone)
        return q

    def reaches(self, kind: Kind) -> Q | None:
        """By hand or by matching, whatever other rules say."""
        found = [q for q in (self.by_hand(kind), self.matching(kind)) if q is not None]
        return None if not found else found[0] if len(found) == 1 else found[0] | found[1]

    @property
    def limit_gone(self) -> bool:
        """All of what a field was set to has been deleted."""
        return any(not self.ids.get(name) for name in self.row.limits)


def _ids(name: str):
    through = ProblemRule._meta.get_field(name).remote_field.through
    other = ProblemRule._meta.get_field(name).m2m_reverse_field_name()
    return ArraySubquery(through._default_manager.filter(
        problemrule=OuterRef("pk")).order_by().values(f"{other}_id"))


def load(tenant, *, enabled: bool = True) -> list[Rule]:
    """The rules of a tenant in their order. Two queries."""
    rows = ProblemRule.objects.filter(tenant=tenant).select_related("team__tenant").annotate(
        **{f"{name}_set": _ids(name) for name in LIMITS}).order_by("position", "created_at", "pk")
    if enabled:
        rows = rows.filter(enabled=True)
    rows = list(rows)
    picks = {False: defaultdict(lambda: defaultdict(list)),
             True: defaultdict(lambda: defaultdict(list))}
    if rows:
        for rule, kind, pk, exclude in ProblemRulePick.objects.filter(
                rule__in=[r.pk for r in rows]).values_list(
                "rule", "object_type", "object_id", "exclude"):
            picks[exclude][rule][kind].append(pk)
    return [Rule(r, {name: getattr(r, f"{name}_set") for name in LIMITS},
                 picks[False][r.pk], picks[True][r.pk]) for r in rows]


def with_rule(objects, kind: Kind, rules: list[Rule]):
    """``objects`` of ``kind`` with the id of their rule as :data:`RULE`."""
    whens = [When(q, then=Value(rule.pk)) for part in ("by_hand", "matching") for rule in rules
             if (q := getattr(rule, part)(kind)) is not None]
    none = Value(None, output_field=UUIDField())
    return objects.annotate(**{
        RULE: Case(*whens, default=none, output_field=UUIDField()) if whens else none})


def rules_for(tenant, kind: Kind, ids, rules: list[Rule] | None = None) -> dict:
    """``{object id: rule}`` for those that have one."""
    rules = load(tenant) if rules is None else rules
    if not rules:
        return {}
    by_pk = {rule.pk: rule.row for rule in rules}
    rows = with_rule(kind.of_tenant(tenant).filter(pk__in=ids).order_by(), kind, rules)
    return {pk: by_pk[rule] for pk, rule in rows.values_list("pk", RULE) if rule is not None}


def rule_for(obj) -> ProblemRule | None:
    kind = KINDS[obj._meta.model_name]
    return rules_for(obj.tenant, kind, [obj.pk]).get(obj.pk)
