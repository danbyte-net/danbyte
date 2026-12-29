"""Which rules a change would newly break or fix, asked before it is live
(#580).

A change set's review and a planned change run their writes for real inside a
transaction that is undone (:mod:`planning.change_sets`). :class:`Watch` sits
in that run: it is told what was written, works out which objects that concerns
- the objects themselves and the ones whose rules read them: a cable's devices
at both ends, a prefix of a new gateway - and judges those before and after.

* Only what is **new** counts: an object that failed a rule before is never
  reported, and never blocks.
* **Unknown** is not a failure. What could be told before and can't be any more
  is listed as such and never blocks.
* The tenant's cabling is not loaded: only the cables around those objects
  (``connections._cables_from``).

Not on ordinary saves. Changing a shared row - a device role, a region -
concerns every object that uses it; those are left to the next evaluation.

Results hold ids and counts. The words are made for one reader
(:func:`read`), who sees the objects they may view.
"""
from __future__ import annotations

import logging
from collections import defaultdict

from django.db import DatabaseError
from django.db.models import Q

from .interfaces import asks
from .models import CONNECTION_CHECKS, CONNECTION_OBJECT_TYPE, ComplianceRule

log = logging.getLogger("danbyte.compliance")

#: Objects one check judges per type; with more, it says it stopped.
MAX_OBJECTS = 5000
#: Results kept per list; the counts are whole.
MAX_LISTED = 200

FAILED, UNKNOWN, PASSED = "failed", "unknown", "passed"


class WouldFail(Exception):
    """A rule would newly fail, and the caller asked to be told first."""

    def __init__(self, found: dict, new=frozenset()):
        super().__init__("A compliance rule would newly fail.")
        self.found = found
        self.new = frozenset(new)


class Blocked(WouldFail):
    """A rule set to block merging would newly fail."""


def rules_for(tenant, blocking: bool = False) -> list[ComplianceRule]:
    """Not the ones on configurations: a change here changes nothing on the device."""
    qs = ComplianceRule.objects.filter(tenant=tenant, enabled=True).exclude(check_type="config")
    return list(qs.filter(blocks=True) if blocking else qs)


# ─── what a change concerns ──────────────────────────────────────────────────


def _rule_models() -> dict:
    from .engine import _models

    return _models()


class Concern:
    """The objects to judge: per object type for the rules that read an object
    and what hangs off it, and per connection check, whose neighbours are
    further away."""

    def __init__(self, data: dict | None = None):
        from uuid import UUID

        self.ids: dict[str, set] = defaultdict(set)
        for key, ids in (data or {}).items():
            self.ids[key] = {UUID(i) for i in ids}

    def add(self, other: Concern) -> None:
        for key, ids in other.ids.items():
            self.ids[key] |= ids

    def dump(self) -> dict:
        return {k: sorted(map(str, v)) for k, v in self.ids.items() if v}


def _concerns(tenant, rows: list[tuple[str, object]], checks: set, gone=()) -> Concern:
    """What writing ``rows`` (``(model label, pk)``) concerns, read from the
    database as it is now. ``gone``: those about to be deleted, which also
    concerns what points at them."""
    from django.apps import apps

    from api import models as m

    out = Concern()
    models = _rule_models()
    slug_of = {model: slug for slug, model in models.items()}
    by_model: dict = defaultdict(set)
    for label, pk in rows:
        by_model[apps.get_model(label)].add(pk)
    ids = out.ids
    # Itself, and the device, machine or prefix it is a part of.
    for model, pks in by_model.items():
        if model in slug_of:
            ids[slug_of[model]] |= pks
        for f in model._meta.concrete_fields:
            if f.is_relation and f.related_model in (m.Device, m.VirtualMachine, m.Prefix):
                ids[slug_of[f.related_model]] |= set(
                    model._base_manager.filter(pk__in=pks, **{f"{f.name}__isnull": False})
                    .values_list(f.attname, flat=True))
    get = by_model.get
    if get(m.VLAN):
        ids["prefix"] |= set(m.Prefix.objects.filter(
            vlan__in=get(m.VLAN)).values_list("pk", flat=True))
    if get(m.FHRPGroup):
        ids["prefix"] |= set(m.FHRPGroup.objects.filter(
            pk__in=get(m.FHRPGroup), virtual_ip__isnull=False
        ).values_list("virtual_ip__prefix_id", flat=True))
    if get(m.VirtualChassis):
        ids["device"] |= set(m.Device.objects.filter(
            virtual_chassis__in=get(m.VirtualChassis)).values_list("pk", flat=True))
    leaving: dict = defaultdict(set)
    for label, pk in gone:
        leaving[apps.get_model(label)].add(pk)
    for target, pks in leaving.items():
        for slug, model in models.items():
            for f in model._meta.concrete_fields:
                if f.is_relation and f.related_model is target:
                    ids[slug] |= set(model._base_manager.filter(
                        **{f"{f.name}__in": pks}).values_list("pk", flat=True)[:MAX_OBJECTS])
    if "interfaces" in checks:
        # Its cable, and the role of what is at the other end.
        ids["device"] |= _around(tenant, ids["device"], get(m.Cable))
    if "uplinks" in checks:
        ids["uplinks"] = _around(tenant, ids["device"], get(m.Cable))
    if "power_feeds" in checks:
        start = set(ids["device"])
        terms = m.CableTermination.objects.filter(
            Q(cable__in=get(m.Cable) or ()) | Q(cable__terminations__power_feed__in=get(
                m.PowerFeed) or ()))
        for a, b in terms.values_list("power_port__device_id", "power_outlet__device_id"):
            start |= {a, b}
        start.discard(None)
        from .connections import powered_by

        ids["power_feeds"] = powered_by(tenant, start) if start else set()
    if "single_point" in checks:
        # What is at a site and what depends on what: only whole devices.
        ids["single_point"] |= set(m.Device.objects.filter(
            Q(pk__in=get(m.Device) or ())
            | Q(dependencies__upstream__in=leaving.get(m.Device) or ()),
            site__isnull=False).values_list("site_id", flat=True))
    return out


def _around(tenant, devices: set, cables) -> set:
    """``devices``, the devices cabled to them and those at the ends of
    ``cables``, with their whole stacks: whose uplinks may change."""
    from api.models import CableTermination, Device

    from .connections import Network

    ports: dict = defaultdict(set)
    if cables:
        for a, b, c in CableTermination.objects.filter(cable__in=cables).values_list(
            "interface_id", "front_port_id", "rear_port_id"
        ):
            for kind, pk in (("interface", a), ("front_port", b), ("rear_port", c)):
                if pk is not None:
                    ports[kind].add(pk)
    if not devices and not ports:
        return set()
    out = set(devices)
    near = Network(tenant, devices, ports)
    for device in devices:
        out |= {far for far, _port in near.ends.get(device, ())}
    if ports:
        # Everything cabled through those ports; a panel's other runs come
        # along, which costs a little and changes nothing.
        out |= near.cabled
    stacks = set(Device.objects.filter(
        pk__in=out, virtual_chassis__isnull=False).values_list("virtual_chassis_id", flat=True))
    if stacks:
        out |= set(Device.objects.filter(
            virtual_chassis__in=stacks).values_list("pk", flat=True))
    return out


# ─── judging them ────────────────────────────────────────────────────────────


class State:
    """What the rules said about the concerned objects at one moment."""

    def __init__(self):
        #: (rule id, object type, pk) → failed | unknown, passing left out.
        self.states: dict = {}
        self.facts: dict = {}
        self.details: dict = {}
        #: Names of failing and unknown objects and of what results mention.
        self.names: dict = {}
        self.present: dict[str, set] = {}
        #: rule id → why it was not judged.
        self.skipped: dict = {}


def _judge_all(tenant, rules, concern: Concern) -> State:
    from api.dependencies import _edges, build_graph

    from . import connections
    from .engine import Plan, _judge, _listing_qs, detail_for, statement_timeout

    models = _rule_models()
    out = State()
    ids = concern.ids
    plan = Plan(tenant, rules, hosts=ids["device"] | ids["virtualmachine"])
    plain = [r for r in rules if r.check_type not in CONNECTION_CHECKS]
    wanted = {t: set(list(ids[t])[:MAX_OBJECTS]) for t in models}

    def base_of(object_type):
        return models[object_type].objects.filter(tenant=tenant, pk__in=wanted[object_type])

    # Only the types something was touched of.
    results, _judged, _unknown, errors = _judge(
        tenant, plan, [r for r in plain if any(wanted.get(t) for t in r.types)], base_of)
    for rule in plain:
        why = errors.get(rule.id) or plan.not_checked(rule)
        if why:
            out.skipped[rule.id] = why
    for rid, by_type in results.items():
        for t, pks in by_type.items():
            for pk in pks:
                out.states[rid, t, pk] = FAILED

    linked = [r for r in rules if r.check_type in CONNECTION_CHECKS]
    ctx = connections._Context(tenant)
    ctx._memo["graph"] = None
    for rule in linked:
        why = plan.error(rule)
        near = ids[rule.check_type]
        if why:
            out.skipped[rule.id] = why
        if why or not near:
            continue
        t = CONNECTION_OBJECT_TYPE[rule.check_type]
        qs = models[t].objects.filter(tenant=tenant, pk__in=list(near)[:MAX_OBJECTS])
        scope_q = plan.scope_q(rule, t)
        if scope_q is not None:
            qs = qs.filter(scope_q)
        judged = set(qs.values_list("pk", flat=True))
        if not judged:
            continue
        if rule.check_type == "uplinks":
            from api.models import Device

            stacks = {ctx.devices[pk][1] for pk in judged if pk in ctx.devices} - {None}
            ctx._memo["network"] = connections.Network(tenant, judged | set(
                Device.objects.filter(virtual_chassis__in=stacks).values_list("pk", flat=True)))
        elif rule.check_type == "power_feeds":
            ctx._memo["power"] = connections.Power(tenant, judged)
        elif ctx._memo["graph"] is None:
            # Not the cached one: this transaction may have changed it.
            ctx._memo["graph"] = build_graph(_edges(tenant.pk))
        with statement_timeout():
            found = connections._CHECKS[rule.check_type](ctx, rule, judged)
        for pk, (state, facts) in found.items():
            out.facts[rule.id, t, pk] = facts
            if state != PASSED:
                out.states[rule.id, t, pk] = state

    # Names and reasons are taken now: after the run is undone, what it made
    # is gone.
    by_id = {r.id: r for r in rules}
    for t, model in models.items():
        keys = [k for k in out.states if k[1] == t]
        known = wanted[t] | (ids["uplinks"] | ids["power_feeds"] if t == "device" else set()) | (
            ids["single_point"] if t == "site" else set())
        out.present[t] = set(model.objects.filter(
            tenant=tenant, pk__in=known).values_list("pk", flat=True)) if known else set()
        if not keys:
            continue
        found = {o.pk: o for o in _listing_qs(
            model, t, [by_id[k[0]] for k in keys]).filter(pk__in={k[2] for k in keys})}
        for key in keys:
            rule, obj = by_id[key[0]], found.get(key[2])
            if obj is None:
                continue
            out.names[str(obj.pk)] = str(obj)[:120]
            # What a host has is for who may see it, and this is kept for everyone.
            if rule.check_type not in (*CONNECTION_CHECKS, "expression"):
                out.details[key] = detail_for(
                    rule, obj, plan.eol if rule.check_type == "eol_status" else None,
                    plan.vuln if rule.check_type == "vulnerabilities" else None)
    out.names.update(connections.Namer(tenant, [
        out.facts[k] for k in out.states if k in out.facts]).names)
    return out


class Watch:
    """One run being compared. ``looks`` before and after the writes, then
    :meth:`compare`."""

    def __init__(self, tenant, rules=None, concern: dict | None = None):
        self.tenant = tenant
        self.rules = rules_for(tenant) if rules is None else rules
        self.checks = {r.check_type for r in self.rules} & set(CONNECTION_CHECKS)
        self.reads = self.checks | ({"interfaces"} if any(map(asks, self.rules)) else set())
        self.concern = Concern(concern)
        self.after: State | None = None

    def starts(self, touched, gone) -> None:
        """Before anything is written: the live objects the run will edit or
        delete, as ``(model label, pk)``."""
        self._look([*touched, *gone], gone)

    def wrote(self, rows) -> None:
        """After the last write, still inside the transaction."""
        self._look(rows, ())
        self.after = _judge_all(self.tenant, self.rules, self.concern)

    def _look(self, rows, gone) -> None:
        if rows:
            self.concern.add(_concerns(self.tenant, rows, self.reads, gone))

    def live(self) -> State:
        """The same objects as they are live: outside the run, or ahead of it."""
        return _judge_all(self.tenant, self.rules, self.concern)

    def compare(self, before: State) -> dict:
        """What the run changed, as kept with a review."""
        after = self.after
        by_id = {r.id: r for r in self.rules}
        lists: dict[str, list] = {"failing": [], "unsure": [], "fixed": []}
        names: dict = {}

        def entry(key, state, moment):
            rule_id, t, pk = key
            rule = by_id[rule_id]
            facts = moment.facts.get(key) or {}
            for i in (str(pk), *facts.get("up", ()), *facts.get("by", ()),
                      *facts.get("feeds", ())):
                if i in moment.names:
                    names[i] = moment.names[i]
            return {
                "rule_id": str(rule_id), "rule": rule.name, "check_type": rule.check_type,
                "severity": rule.severity, "blocks": rule.blocks, "object_type": t,
                "object_id": str(pk), "state": state, "facts": facts,
                "detail": moment.details.get(key, ""),
            }

        for key, state in after.states.items():
            if key[0] in before.skipped:
                continue  # nothing to compare with
            if state == FAILED and before.states.get(key) != FAILED:
                lists["failing"].append(entry(key, state, after))
            elif state == UNKNOWN and key not in before.states and key in before.facts:
                lists["unsure"].append(entry(key, state, after))
        for key, state in before.states.items():
            if (state == FAILED and key not in after.states and key[0] not in after.skipped
                    and key[2] in after.present.get(key[1], ())):
                lists["fixed"].append(entry(key, PASSED, before))
        rank = {"critical": 0, "warning": 1, "info": 2}
        out = {"names": names, "concern": self.concern.dump(), "checks": sorted(self.checks),
               "skipped": [{"rule": by_id[r].name, "reason": why}
                           for r, why in after.skipped.items() if by_id[r].blocks]}
        for name, found in lists.items():
            found.sort(key=lambda e: (not e["blocks"], rank.get(e["severity"], 3), e["rule"],
                                      names.get(e["object_id"], "")))
            out[name], out[f"{name}_count"] = found[:MAX_LISTED], len(found)
        out["partial"] = any(len(v) > MAX_OBJECTS for v in self.concern.ids.values())
        return out


def safely(work, default=None):
    """``work()``, or ``default`` when the database gives up on it: a check
    that can't be made says nothing, it does not stop a review."""
    from django.db import transaction

    try:
        with transaction.atomic():
            return work()
    except DatabaseError:
        log.exception("compliance: could not check a change before it is saved")
        return default


# ─── for one reader ──────────────────────────────────────────────────────────


def blocking(found: dict | None) -> list[dict]:
    return [e for e in (found or {}).get("failing", ()) if e["blocks"]]


def blocking_names(found: dict | None) -> list[str]:
    """The rules that block, each once."""
    return list(dict.fromkeys(e["rule"] for e in blocking(found)))


def read(tenant, user, found: dict | None, new: set[str] = frozenset()) -> dict | None:
    """``found`` in words for ``user``: the objects they may view, and those in
    ``new`` - ids of objects of a set they may see, which are not live. The
    rest is counted in ``hidden``."""
    if found is None:
        return None
    from auth_api import rbac

    from .connections import Namer, sentence
    from .engine import _ROUTES

    models = _rule_models()
    rows = [e for k in ("failing", "unsure", "fixed") for e in found[k]]
    visible: set = set(new)
    for t in {e["object_type"] for e in rows}:
        visible |= {str(pk) for pk in rbac.restrict_queryset(
            models[t].objects.filter(tenant=tenant, pk__in=[
                e["object_id"] for e in rows if e["object_type"] == t]),
            user, tenant, models[t]._meta.model_name, "view").values_list("pk", flat=True)}

    def scope(slug, qs):
        return rbac.restrict_queryset(qs, user, tenant, slug, "view")

    names = found["names"]
    namer = Namer(tenant, [e["facts"] for e in rows], scope,
                  {i: names[i] for i in new if i in names})
    out = {"hidden": 0, "partial": found.get("partial", False),
           "skipped": found.get("skipped", [])}
    may_rules = rbac.has_action(user, tenant, "compliancerule", "view")
    for name in ("failing", "unsure", "fixed"):
        shown = []
        for e in found[name]:
            seen = e["object_id"] in visible
            # A rule that blocks says so to whoever it stops.
            if not (seen and may_rules) and not (e["blocks"] and name == "failing"):
                out["hidden"] += 1
                continue
            text = e["detail"]
            if e["check_type"] in CONNECTION_CHECKS and name != "fixed":
                text = sentence(e["check_type"], e["state"], e["facts"], namer)
            shown.append({
                "rule_id": e["rule_id"], "rule": e["rule"], "severity": e["severity"],
                "blocks": e["blocks"], "object_type": e["object_type"],
                "object_route": _ROUTES.get(e["object_type"]),
                "object_id": e["object_id"] if seen else None,
                "object": names.get(e["object_id"], "") if seen else "(restricted)",
                "live": seen and e["object_id"] not in new,
                "detail": text if seen else "",
            })
        out[name] = shown
        out["hidden"] += found[f"{name}_count"] - len(found[name])
    out["blocked"] = len(blocking(found))
    return out


def summary(tenant, user, found, new=frozenset()) -> str:
    """The first blocking failure in a sentence, for a refusal."""
    rows = [e for e in read(tenant, user, found, new)["failing"] if e["blocks"]]
    first = rows[0]
    text = f"{first['object']} would newly fail {first['rule']}"
    if first["detail"]:
        text += f": {first['detail'][0].lower()}{first['detail'][1:]}"
    more = len(rows) - 1
    return f"{text}, and {more} more." if more else f"{text}."


def may_override(user, tenant) -> bool:
    from auth_api import rbac

    return rbac.has_action(user, tenant, "compliancerule", "override_block")


__all__ = ["Blocked", "Watch", "WouldFail", "blocking", "blocking_names", "may_override", "read", "rules_for",
           "safely", "summary"]
