"""Which approvals a change set needs, by the tenant's rules (#582).

A rule has one condition (:class:`planning.models.ApprovalRule.When`) and asks
for a number of people of one or both kinds of approval, optionally from one
group. Every rule that applies counts; :func:`asks` puts what they ask
together.

Nothing here may make a rule weaker without anybody saying so. A rule that
can't be judged counts as one that applies:

* one that names a site, tag, role or type that is gone, for every set;
* one about sites, for a change that is at no site (a VRF is everybody's);
* one about risk, for a set nobody chose a risk for;
* any of them, when what the set touches could not be worked out.

What a set touches is looked up before and after its changes are run
(:class:`Touched`), so moving a device out of a site, or taking off its tag, is
still a change there. Before, the tag is on it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import cache

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import ForeignKey, Q, UUIDField
from django.db.models.deletion import Collector, ProtectedError, RestrictedError

from auth_api.site_paths import SITE_PATHS, alternatives

from .models import ApprovalKind, ApprovalRule, ChangeSetRisk, PlannedChangeKind

log = logging.getLogger(__name__)

When = ApprovalRule.When
TECHNICAL, BUSINESS = ApprovalKind.TECHNICAL, ApprovalKind.BUSINESS

#: The most people one rule can ask for.
MAX_PEOPLE = 5

#: What a set can be asked to say before a business approval, and its columns.
FIELDS: dict[str, tuple[str, ...]] = {
    "description": ("description",),
    "risk": ("risk",),
    "planned": ("planned_from", "planned_to"),
    "impact": ("impact",),
    "rollback": ("rollback",),
    "change_number": ("change_number",),
}
DEFAULT_FIELDS = ("description", "risk", "planned")

_RANK = {ChangeSetRisk.LOW: 1, ChangeSetRisk.MEDIUM: 2, ChangeSetRisk.HIGH: 3}
#: What could not be worked out: every rule applies.
UNKNOWN = {"unknown": True}


def rank(risk: str) -> int:
    """None chosen counts as the highest."""
    return _RANK.get(risk, 3)


# ─── The rules of a tenant ───────────────────────────────────────────────────

def rules_of(tenant) -> list[ApprovalRule]:
    """The tenant's rules, each with ``gone``: the names of what it is about
    that no longer exists. The setting on without any rule is the one rule it
    was before there were rules."""
    from core.models import TenantSettings

    rules = list(ApprovalRule.objects.filter(tenant=tenant))
    if not rules:
        on = (TenantSettings.objects.filter(tenant=tenant)
              .values_list("change_sets_need_approval", flat=True).first())
        rules = [ApprovalRule(tenant=tenant, technical=1)] if on else []
    for rule in rules:
        rule.gone = _gone(rule)
    return rules


def named(rule) -> dict[str, str]:
    """``{id: name}`` of what the rule is about, as far as it exists."""
    from api.field_labels import type_names
    from api.models import DeviceRole, Site
    from core.models import Tag

    from .planned_changes import model_for_label

    ids = [str(m) for m in rule.match or []]
    if rule.when == When.TYPES:
        models = {i: model_for_label(i) for i in ids}
        return {i: type_names(m)[1] for i, m in models.items() if m is not None}
    if rule.when == When.RISK:
        return {i: ChangeSetRisk(i).label for i in ids if i in ChangeSetRisk.values}
    rows = {
        When.SITES: Site.objects.filter(tenant_id=rule.tenant_id),
        When.ROLES: DeviceRole.objects.filter(tenant_id=rule.tenant_id),
        When.TAGS: Tag.objects.filter(Q(tenant_id=rule.tenant_id) | Q(tenant=None)),
    }.get(rule.when)
    if rows is None:
        return {}
    model = rows.model
    good = []
    for i in ids:
        try:
            good.append(model._meta.pk.to_python(i))
        except Exception:  # noqa: BLE001 - not an id: gone
            continue
    return {str(pk): name for pk, name in rows.filter(pk__in=good).values_list("pk", "name")}


def _gone(rule) -> list[str]:
    if rule.when in (When.ALWAYS, When.DELETES):
        return []
    there = named(rule)
    names = rule.names or {}
    out = [names.get(str(i)) or "something deleted" for i in rule.match or []
           if str(i) not in there]
    return out if rule.match else ["something deleted"]


def group_name(rule, kind) -> str:
    from django.contrib.auth.models import Group

    pk = getattr(rule, f"{kind}_group")
    if pk is None:
        return ""
    return (Group.objects.filter(pk=pk).values_list("name", flat=True).first()
            or (rule.names or {}).get(f"group:{pk}") or "a deleted group")


def _list(names) -> str:
    names = list(names)
    return " or ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def condition(rule) -> str:
    """"Something changes at Amsterdam or Utrecht"."""
    label = When(rule.when).label
    if rule.when in (When.ALWAYS, When.DELETES):
        return label
    there = named(rule)
    names = [there.get(str(i)) or (rule.names or {}).get(str(i)) or "something deleted"
             for i in rule.match or []]
    if rule.when == When.RISK:
        names = [n.lower() for n in names]
    return f"{label} {_list(names) or 'something deleted'}"


def _asks_text(kind, people, group) -> str:
    who = "person" if people == 1 else "people"
    return f"{people} {who}{f' from {group}' if group else ''} ({kind})"


def sentence(rule) -> str:
    """"Always: 1 person (technical)", for the change log and reports."""
    said = [_asks_text(kind, getattr(rule, kind), group_name(rule, kind))
            for kind in (TECHNICAL, BUSINESS) if getattr(rule, kind)]
    return f"{condition(rule)}: {' and '.join(said)}"


# ─── What a set touches ──────────────────────────────────────────────────────

#: Types whose rows are found another way than by a path to a device: the
#: ends of a cable, the members of a stack.
def _special(model, pks):
    from api.cable_scope import _DEVICE_POINTS
    from api.models import CableTermination, Device

    if model._meta.model_name == "cable":
        fields = [*(f"{p}__device_id" for p in _DEVICE_POINTS),
                  "power_feed__power_panel__site_id", "circuit_termination__site_id"]
        for row in CableTermination.objects.filter(cable_id__in=pks).values_list(
                "cable_id", *fields):
            for pk in row[1:-2]:
                if pk is not None:
                    yield row[0], "device", pk
            for pk in row[-2:]:
                if pk is not None:
                    yield row[0], "site", pk
    elif model._meta.model_name == "virtualchassis":
        for vc, pk, site in Device.objects.filter(virtual_chassis_id__in=pks).values_list(
                "virtual_chassis_id", "pk", "site_id"):
            yield vc, "device", pk
            if site is not None:
                yield vc, "site", site


def _end(model, path):
    for part in path.split("__"):
        model = model._meta.get_field(part).related_model
    return model


@cache
def _ways(model) -> dict[str, tuple[str, ...]]:
    """The ORM paths from a row of ``model`` to the site, device and virtual
    machine it belongs to, or names itself."""
    from api.models import Device, Site, VirtualMachine

    out: dict[str, set] = {"site": set(), "device": set(), "vm": set()}
    kinds = {Device: "device", VirtualMachine: "vm", Site: "site"}
    if model in kinds:
        out[kinds[model]].add("pk")

    def own(m, before=""):
        for path in alternatives(SITE_PATHS.get(m._meta.model_name) or ""):
            if not path or path == "id":
                continue
            yield "site", before + path
            holder = path.rpartition("__")[0]
            if holder and kinds.get(_end(m, holder)) in ("device", "vm"):
                yield kinds[_end(m, holder)], before + holder

    for kind, path in own(model):
        out[kind].add(path)
    if model not in kinds:
        for f in model._meta.concrete_fields:
            if not isinstance(f, ForeignKey):
                continue
            kind = kinds.get(f.related_model)
            if kind:
                out[kind].add(f.name)
            for k, path in own(f.related_model, f"{f.name}__"):
                if k != "site":  # the site of what it only points at is not its own
                    out[k].add(path)
    return {k: tuple(sorted(v)) for k, v in out.items()}


def _pairs(model, pks):
    ways = _ways(model)
    paths = [(kind, p) for kind, ps in ways.items() for p in ps]
    if not paths:
        return
    rows = model._base_manager.filter(pk__in=pks).values_list("pk", *(p for _k, p in paths))
    for row in rows:
        for (kind, _p), value in zip(paths, row[1:], strict=True):
            if value is not None:
                yield row[0], kind, value


class Touched:
    """What the changes of a set touch. :meth:`look` before they are run and
    again after, inside the transaction; :meth:`found` is the two together."""

    def __init__(self, changes):
        from .change_sets import pk_in
        from .planned_changes import model_for_label

        self.changes = changes = list(changes)
        self.rows: dict = {}  # model -> {pk: change}
        self.types, self.tags, self.roles = set(), set(), set()
        self.sites: dict = {pc.pk: set() for pc in changes}
        self.deletes = any(pc.kind == PlannedChangeKind.DELETE for pc in changes)
        self.lost = False
        self._deleted: dict = {}
        for pc in changes:
            model = model_for_label(pc.object_type)
            self.types.add(pc.object_type)
            self.types |= {r["type"] for r in (pc.made or {}).get("rows", [])}
            self.sites[pc.pk] |= {str(s) for s in (pc.object_site_id, pc.far_site_id) if s}
            if model is None:
                self.lost = True
                continue
            pk = pk_in(model, pc.object_id)
            self.rows.setdefault(model, {})[pk] = pc.pk
            if pc.kind == PlannedChangeKind.DELETE:
                self._deleted.setdefault(model, []).append(pk)

    def look(self) -> None:
        """What goes wrong here must not stop a review, and must not leave a
        rule out either: then every rule applies."""
        try:
            with transaction.atomic():
                self._look()
        except Exception:  # noqa: BLE001
            log.exception("could not work out what a change set touches")
            self.lost = True

    def _look(self) -> None:
        from api.models import Device, Site, VirtualMachine
        from core.models import TaggedItem

        at: dict = {"site": set(), "device": set(), "vm": set()}
        on: dict = {}  # (kind, device or VM) -> the changes on it
        for model, pks in self.rows.items():
            for pairs in (_pairs(model, list(pks)), _special(model, list(pks))):
                for pk, kind, value in pairs:
                    at[kind].add(value)
                    if kind == "site":
                        self.sites[pks[pk]].add(str(value))
                    else:
                        on.setdefault((kind, value), []).append(pks[pk])
        for model, pks in self._deleted.items():
            for m, more in _going(model, pks):
                self.types.add(m)
                if m == "api.device":
                    at["device"] |= more
                elif m == "api.virtualmachine":
                    at["vm"] |= more
        for model, kind in ((Device, "device"), (VirtualMachine, "vm")):
            for pk, role, site in model.objects.filter(pk__in=at[kind]).values_list(
                    "pk", "role_id", "site_id"):
                if role is not None:
                    self.roles.add(str(role))
                if site is not None:
                    at["site"].add(site)
                    for change in on.get((kind, pk), ()):
                        self.sites[change].add(str(site))
        tagged = {m: set(pks) for m, pks in self.rows.items()}
        for model, kind in ((Device, "device"), (VirtualMachine, "vm"), (Site, "site")):
            tagged.setdefault(model, set()).update(at[kind])
        q = Q(pk__in=[])
        for model, pks in tagged.items():
            if pks and hasattr(model, "tags") and isinstance(model._meta.pk, UUIDField):
                q |= Q(content_type=ContentType.objects.get_for_model(model),
                       object_id__in=list(pks))
        self.tags |= {str(t) for t in TaggedItem.objects.filter(q).values_list(
            "tag_id", flat=True).distinct()}

    def found(self) -> dict:
        """Plain JSON, kept with the set's review."""
        if self.lost:
            return dict(UNKNOWN)
        return {
            "types": sorted(self.types), "tags": sorted(self.tags),
            "roles": sorted(self.roles), "deletes": self.deletes,
            "sites": sorted(set().union(*self.sites.values())) if self.sites else [],
            # A change at no site is one for every site.
            "anywhere": any(not s for s in self.sites.values()),
        }


def _going(model, pks):
    """``(type, ids)`` of what goes along when these are deleted."""
    objs = list(model._base_manager.filter(pk__in=pks))
    if not objs:
        return
    c = Collector(using="default", origin=objs[0])
    try:
        c.collect(objs)
    except (ProtectedError, RestrictedError):
        return  # whatever is in the way has its own change, or the delete fails
    found: dict = {}
    for m, rows in c.data.items():
        found.setdefault(m, set()).update(r.pk for r in rows)
    for qs in c.fast_deletes:
        found.setdefault(qs.model, set()).update(qs.values_list("pk", flat=True))
    for m, ids in found.items():
        if ids:
            label = m._meta.label_lower
            yield ("api.cable" if label == "api.cabletermination" else label), ids


# ─── Which rules apply, and what they ask together ───────────────────────────

def applies(rule, facts, risk) -> bool | None:
    """Whether ``rule`` applies to a set that touches ``facts`` (of
    :class:`Touched`; None before its first review). None: not known yet."""
    if rule.when == When.ALWAYS or getattr(rule, "gone", None):
        return True
    if rule.when == When.RISK:
        return rank(risk) >= min((rank(m) for m in rule.match), default=0)
    if facts is None:
        return None
    if facts.get("unknown"):
        return True
    if rule.when == When.DELETES:
        return facts["deletes"]
    match = {str(m) for m in rule.match}
    hit = bool(match & set(facts[rule.when]))
    return hit or (rule.when == When.SITES and facts["anywhere"])


@dataclass
class Ask:
    """So many people of one kind, from one group or anybody with the right."""

    kind: str
    people: int
    group: int | None = None
    group_name: str = ""
    why: list[str] = field(default_factory=list)

    def as_json(self) -> dict:
        return {"kind": self.kind, "people": self.people, "group": self.group,
                "group_name": self.group_name, "why": self.why}


def asks(rules, facts, risk) -> tuple[list[Ask], bool]:
    """What the rules that apply ask together, and whether some of them can't
    be judged before the set is reviewed. Per kind and group the most people
    any of them asks for; one approval counts for each it fits."""
    out: dict = {}
    later = False
    for rule in rules:
        hit = applies(rule, facts, risk)
        if hit is None:
            later = True
        if not hit:
            continue
        why = condition(rule)
        if rule.gone:
            why = f"Every set, as a rule names what no longer exists: {_list(rule.gone)}"
        for kind in (TECHNICAL, BUSINESS):
            people = getattr(rule, kind)
            if not people:
                continue
            group = getattr(rule, f"{kind}_group")
            ask = out.setdefault((kind, group), Ask(str(kind), 0, group, group_name(rule, kind)))
            ask.people = max(ask.people, people)
            if why not in ask.why:
                ask.why.append(why)
    found = []
    for (kind, group), ask in out.items():
        # Anybody, when a group already gives as many: one line, not two.
        over = next((a for (k, g), a in out.items()
                     if group is None and g is not None and k == kind
                     and a.people >= ask.people), None)
        if over is None:
            found.append(ask)
        else:
            over.why += [w for w in ask.why if w not in over.why]
    found.sort(key=lambda a: (a.kind != TECHNICAL, a.group_name))
    return found, later


def problem(rule, pools=None) -> str:
    """Why nobody can meet ``rule`` as things are, or ""."""
    from django.contrib.auth.models import Group

    from .approval import able

    for kind in (TECHNICAL, BUSINESS):
        people, group = getattr(rule, kind), getattr(rule, f"{kind}_group")
        if not people:
            continue
        what = "technical" if kind == TECHNICAL else "business"
        if group is not None and not Group.objects.filter(pk=group).exists():
            return f"The group {group_name(rule, kind)} is deleted, so nobody can give the " \
                   f"{what} approval."
        n = len(able(rule.tenant, kind, group))
        where = f" in {group_name(rule, kind)}" if group is not None else ""
        if not n:
            return f"Nobody{where} can give the {what} approval."
        if n < people:
            return f"Only {n} {'person' if n == 1 else 'people'}{where} can give the {what} " \
                   f"approval, and it asks for {people}."
    return ""


def fields_of(tenant) -> list[str]:
    """What a set must say before a business approval."""
    from core.models import TenantSettings

    chosen = (TenantSettings.objects.filter(tenant=tenant)
              .values_list("change_set_fields", flat=True).first())
    return [f for f in FIELDS if f in (DEFAULT_FIELDS if chosen is None else chosen)]


def missing(cs) -> list[str]:
    """The fields asked for that ``cs`` leaves empty."""
    return [f for f in fields_of(cs.tenant)
            if not all(getattr(cs, col) for col in FIELDS[f])]


def follow(tenant) -> None:
    """The setting is on while there are rules: what is behind the old field
    of the API, and what a release from before the rules goes by."""
    from core.models import TenantSettings

    row = TenantSettings.for_tenant(tenant)
    on = ApprovalRule.objects.filter(tenant=tenant).exists()
    if row.change_sets_need_approval != on:
        row.change_sets_need_approval = on
        row.save(update_fields=["change_sets_need_approval"])


def set_simple(tenant, on: bool) -> None:
    """The old switch: on makes the one rule it stood for when there is none,
    off takes that rule away and leaves any other."""
    plain = {"when": When.ALWAYS, "technical": 1, "technical_group": None, "business": 0}
    if on:
        if not ApprovalRule.objects.filter(tenant=tenant).exists():
            ApprovalRule.objects.create(tenant=tenant, when=When.ALWAYS, technical=1)
    else:
        for rule in ApprovalRule.objects.filter(tenant=tenant, **plain):
            rule.delete()
    follow(tenant)


def labels() -> dict[str, str]:
    """The types a rule can name, with their names."""
    from api.field_labels import type_names

    from .change_sets import COLLECTABLE

    return {label: type_names(apps.get_model(label))[1] for label in COLLECTABLE}
