"""Tags that rules set (#616): the tag rules under *Tags → Automatic*, and the tags a
compliance rule puts on what fails it.

A rule looks at the hosts the person who saved it may change, asked anew every time.
Of each it knows three things: the tags it wants there, that it wants none, or that it
can't tell - a host nobody read keeps what it has. :class:`compliance.models.AutomaticTag`
has one row per tag, host and rule; ``core.TaggedItem.automatic`` says the same on the
tag itself, for whoever shows it. A tag somebody set by hand has neither and is left
alone, unless the rule says otherwise.

:func:`touch` notes a host that changed, and a background job looks at those hosts only.
A nightly run (``manage.py automatic_tags``) looks at all of them, for what changes by
itself: a read that got too old.
"""
from __future__ import annotations

import copy
import logging
from collections import defaultdict
from dataclasses import dataclass, field

from django.db import connection, transaction
from django.db.models import BooleanField, Count, Exists, OuterRef, Q, Value
from django.utils import timezone

from core.expressions import leaves

from . import os_support
from .models import AutomaticTag, ComplianceRule, TagCheckDue, TagRule, TagRuleException

log = logging.getLogger("danbyte.compliance")

#: The object types a rule can tag, with the column that points at one.
HOSTS = {"device": "device_id", "virtualmachine": "virtual_machine_id"}
JOB_TIMEOUT = 25 * 60
#: Compliance rules that set tags.
SETS_TAGS = Q(fail_tags__isnull=False) | Q(pass_tags__isnull=False)
#: Checks that tell a host that passes from one nobody knows of. The others also pass a
#: host without a platform, or one whose programs were never read.
KNOWS_PASSED = frozenset({"expression", "required", "forbidden", "regex", "required_tag",
                          "required_cf", "coverage", "uplinks", "power_feeds", "config"})
#: Hosts one job looks at before it hands over to the next.
AT_ONCE = 2000
NOBODY = "The person who saved this rule can't change these hosts any more. Save it again."


# ─── rules ───────────────────────────────────────────────────────────────────


@dataclass
class Found:
    """What a rule says about the hosts of one type."""

    #: ``{host: tags it wants there}``, never empty sets.
    wanted: dict = field(default_factory=dict)
    #: Hosts it wants none of its tags on.
    without: set = field(default_factory=set)
    #: Hosts it can't tell of: nothing changes there, but for :attr:`claims`.
    unknown: set = field(default_factory=set)
    #: Tags that say a host was checked: they go when that is no longer known.
    claims: frozenset = frozenset()
    #: Of the unknown hosts those where that is only for want of an end of support: the
    #: rule's tags go there. An OS nobody knows the dates of is not an old one.
    undated: set = field(default_factory=set)
    error: str = ""


def version_leaf(condition) -> dict | None:
    """The one part of a condition that version steps apply to: a package or software
    that is there. None when there is no such part, or more than one."""
    hits = [node for _path, node in leaves(condition)
            if node.get("kind") == "has" and node["field"] in ("package", "software", "dotnet")
            and not node["negated"]]
    return hits[0] if len(hits) == 1 else None


def asks_support(ast) -> bool:
    return any(node.get("field") in os_support.KEYS for _path, node in leaves(ast))


def with_version(condition, version):
    """``condition`` for one step."""
    if version is None:
        return condition
    condition = copy.deepcopy(condition)
    leaf = version_leaf(condition)
    leaf["match"] = {**leaf["match"], "version": version}
    return condition


def _model(object_type: str):
    from .engine import _models

    return _models()[object_type]


def _sets(rule: ComplianceRule) -> set:
    return {*rule.fail_tags.all(), *rule.pass_tags.all()}


def tags_asked(rule) -> set[str]:
    """The tags a rule's conditions ask for, as ids."""
    from .tag_uses import tag_ids_in

    if isinstance(rule, TagRule):
        return tag_ids_in(rule.condition)
    asked = tag_ids_in(rule.scope) | tag_ids_in(rule.condition)
    if rule.tag:
        from core.models import Tag

        asked |= {str(pk) for pk in Tag.objects.filter(
            Q(tenant=rule.tenant_id) | Q(tenant__isnull=True), slug=rule.tag).values_list(
            "pk", flat=True)}
    return asked


def chained(rule, tag_ids, asked=None) -> set[str]:
    """Tags that would make one rule follow another, as ids: one this rule sets and a
    rule that sets tags asks for, or the other way round. Rules never wait for each
    other, so the order they run in says nothing."""
    from .tag_uses import automatic_ids

    sets = {str(t) for t in tag_ids}
    asked = tags_asked(rule) if asked is None else asked
    if not sets:
        return set()
    others = [r for m in (
        TagRule.objects.filter(tenant=rule.tenant_id),
        ComplianceRule.objects.filter(SETS_TAGS, tenant=rule.tenant_id).distinct(),
    ) for r in m if r.pk != rule.pk]
    out = sets & asked
    for other in others:
        out |= sets & tags_asked(other)
    return out | {str(t) for t in automatic_ids([int(a) for a in asked if a.isdecimal()])}


def reach(tenant, user, object_type: str):
    """The hosts ``user`` may change: what a rule of theirs may tag."""
    from auth_api import rbac

    rows = _model(object_type).objects.filter(tenant=tenant)
    if user is None or not user.is_active:
        return rows.none()
    return rbac.restrict_queryset(rows, user, tenant, object_type, "change")


def _may_set_tags(tenant, user) -> bool:
    from auth_api import rbac

    return user is not None and user.is_active and rbac.has_action(
        user, tenant, "tag", "change")


def judge(rule: TagRule, object_type: str, steps, hosts=None, user=None, among=None) -> Found:
    """What a tag rule says. ``steps`` are ``[(version, tag ids)]``; ``hosts`` limits it
    to those ids. ``among`` are the hosts to look at, else the ones ``user`` may change.
    Also for a rule that is not saved."""
    from django.db import DatabaseError

    from .engine import Plan, _query_error, statement_timeout
    from .installed import TooBroad

    out = Found()
    shell = ComplianceRule(tenant=rule.tenant, name=rule.name, check_type="expression",
                           object_types=rule.object_types, condition=rule.condition)
    plan = Plan(rule.tenant, [shell])
    out.error = plan.error(shell) or ""
    if out.error:
        return out
    base = reach(rule.tenant, user, object_type) if among is None else \
        _model(object_type).objects.filter(tenant=rule.tenant, pk__in=among)
    if hosts is not None:
        base = base.filter(pk__in=hosts)
    try:
        with statement_timeout():
            left = set(base.values_list("pk", flat=True))
            all_hosts = left
            out.without = left & exceptions(rule, object_type)
            left = left - out.without
            rows = _model(object_type).objects.filter(tenant=rule.tenant)
            if hosts is not None:
                rows = rows.filter(pk__in=hosts)
            for version, tags in steps:
                yes, no = plan.both(with_version(rule.condition, version), object_type)
                fits = left & set(rows.filter(yes).values_list("pk", flat=True))
                out.wanted.update(dict.fromkeys(fits, frozenset(tags)))
                # Only a host the step surely does not fit gets to the next one.
                left = left & set(rows.filter(no).values_list("pk", flat=True))
    except (DatabaseError, TooBroad) as exc:
        return Found(error=_query_error(exc))
    out.without |= left
    out.unknown = all_hosts - set(out.wanted) - out.without
    if out.unknown and asks_support(rule.condition):
        left = out.unknown
        for version, _tags in steps:
            left = left & set(rows.filter(plan.both(
                with_version(rule.condition, version), object_type, settle=False)[1]
            ).values_list("pk", flat=True))
        out.undated = left
    return out


def judge_compliance(rule: ComplianceRule, object_type: str, hosts=None) -> Found:
    """The same of a compliance rule: tags for what fails it, and for what passes."""
    from .engine import Plan, _judge

    fail = frozenset(t.pk for t in rule.fail_tags.all())
    passed = frozenset(t.pk for t in rule.pass_tags.all())
    plan = Plan(rule.tenant, [rule])
    base = reach(rule.tenant, rule.fail_tags_by, object_type)
    if hosts is not None:
        base = base.filter(pk__in=hosts)
    every = set(base.values_list("pk", flat=True))
    results, judged, unknown, errors = _judge(
        rule.tenant, plan, [rule], lambda t: base if t == object_type else
        _model(t).objects.none())
    if errors[rule.id]:
        return Found(error=errors[rule.id])
    if rule.id not in results:   # nothing to judge on: nobody knows of any host
        return Found(unknown=every, claims=passed)
    failing = set(results[rule.id].get(object_type, ())) & every
    unsure = set(unknown.get((rule.id, object_type), ())) & every - failing
    short = judged.get((rule.id, object_type))
    if short is not None:
        unsure |= every - set(short) - failing
    out = Found(unknown=unsure, claims=passed)
    if unsure and rule.check_type == "expression" and (
            asks_support(rule.scope) or asks_support(rule.condition)):
        rows = _model(object_type).objects.filter(tenant=rule.tenant, pk__in=unsure)
        out.undated = set(rows.filter(
            plan.both(rule.scope, object_type, settle=False)[1]
            | plan.both(rule.condition, object_type, settle=True)[0]
        ).values_list("pk", flat=True))
    if fail:
        out.wanted = dict.fromkeys(failing, fail)
    rest = every - unsure - failing
    if passed and rest:
        inside = rest if rule.scope is None else rest & set(base.filter(
            plan.both(rule.scope, object_type)[0]).values_list("pk", flat=True))
        out.wanted |= dict.fromkeys(inside, passed)
    out.without = every - unsure - set(out.wanted)
    return out


def tagged_counts(request, tenant, rules) -> dict:
    """``{rule id: (hosts, hosts that pass)}``: how many hosts have a tag of each rule, of
    those the reader may view. ``hosts`` of a compliance rule are the ones that fail it.
    The number of queries does not grow with the rules."""
    from auth_api import rbac

    out = {r.pk: [0, 0] for r in rules}
    passes = ComplianceRule.pass_tags.through.objects.filter(
        compliancerule_id=OuterRef("compliance_rule"), tag_id=OuterRef("tag"))
    kinds = (("tag_rule", [r.pk for r in rules if isinstance(r, TagRule)],
              Value(False, output_field=BooleanField())),
             ("compliance_rule", [r.pk for r in rules if isinstance(r, ComplianceRule)],
              Exists(passes)))
    for object_type, column in HOSTS.items():
        mine = None
        if rbac.row_filter(request.user, tenant, object_type, "view") is not True:
            mine = rbac.restrict_queryset(_model(object_type).objects.filter(
                tenant=tenant), request.user, tenant, object_type, "view")
        for own, ids, passed in kinds:
            if not ids:
                continue
            rows = AutomaticTag.objects.filter(
                **{f"{own}__in": ids, f"{column}__isnull": False})
            if mine is not None:
                rows = rows.filter(**{f"{column}__in": mine.order_by().values("pk")})
            for pk, good, n in rows.annotate(good=passed).values(own, "good").annotate(
                    n=Count(column, distinct=True)).order_by().values_list(own, "good", "n"):
                out[pk][good] += n
    return {pk: tuple(v) for pk, v in out.items()}


def tagged_hosts(request, rule) -> int:
    """How many hosts have a tag of ``rule``, of those the reader may view; of a
    compliance rule the ones that fail it."""
    return tagged_counts(request, rule.tenant, [rule])[rule.pk][0]


def not_checked(request, tenant, rules) -> dict:
    """``{rule id: hosts nobody can tell of}`` for the tag rules that are on, of the hosts
    the reader may view: the ones :func:`judge` calls unknown. A rule that can't be judged
    is left out."""
    from django.db import DatabaseError

    from auth_api import rbac
    from core.expressions import may_be_unknown

    from .engine import Plan, statement_timeout
    from .installed import TooBroad

    out = {r.pk: 0 for r in rules if r.enabled}
    asked = [r for r in rules if r.enabled and may_be_unknown(r.condition)]
    shells = {r.pk: ComplianceRule(tenant=tenant, name=r.name, check_type="expression",
                                   object_types=r.object_types, condition=r.condition)
              for r in asked}
    plan = Plan(tenant, list(shells.values()))
    alone = {column: defaultdict(list) for column in HOSTS.values()}
    for e in TagRuleException.objects.filter(rule__in=asked):
        for column, hosts in alone.items():
            if getattr(e, column):
                hosts[e.rule_id].append(getattr(e, column))
    for rule in asked:
        if plan.error(shells[rule.pk]):
            del out[rule.pk]
            continue
        try:
            with statement_timeout():
                for object_type in rule.object_types:
                    known = None
                    # As in judge(): only a host a step surely does not fit gets to the next.
                    for version, _tags in reversed(steps_of(rule)):
                        yes, no = plan.both(with_version(rule.condition, version), object_type)
                        known = yes | (no if known is None else no & known)
                    rows = _model(object_type).objects.filter(tenant=tenant)
                    base = rbac.restrict_queryset(
                        reach(tenant, rule.runs_as, object_type), request.user, tenant,
                        object_type, "view").exclude(pk__in=alone[HOSTS[object_type]][rule.pk])
                    out[rule.pk] += base.exclude(
                        pk__in=rows.filter(known).order_by().values("pk")).count()
        except (DatabaseError, TooBroad):
            del out[rule.pk]
    return out


def exceptions(rule: TagRule, object_type: str) -> set:
    column = HOSTS[object_type]
    return set(TagRuleException.objects.filter(
        rule=rule, **{f"{column}__isnull": False}).values_list(column, flat=True))


# ─── writing ─────────────────────────────────────────────────────────────────


def _lock(tenant_id) -> None:
    """One at a time per tenant, until the transaction ends."""
    with connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 616))",
                    [str(tenant_id)])


class _Changes:
    """What a run did to the tags of each host, for the change log."""

    def __init__(self):
        self.of = defaultdict(lambda: [set(), set(), set()])

    def add(self, key, tag, rule):
        self.of[key][0].add(tag)
        self.of[key][2].add(rule)

    def remove(self, key, tag, rule):
        self.of[key][1].add(tag)
        self.of[key][2].add(rule)

    def write(self) -> int:
        from audit.bulk import log_automatic_tags
        from core.models import Tag

        names = dict(Tag.objects.filter(pk__in={
            t for a, r, _n in self.of.values() for t in a | r}).values_list("pk", "name"))
        by_type = defaultdict(dict)
        for (object_type, pk), (added, removed, rules) in self.of.items():
            # Handed from one step or rule to another: it never went away.
            both = added & removed
            if added - both or removed - both:
                by_type[object_type][pk] = (added - both, removed - both, rules)
        n = 0
        for object_type, hosts in by_type.items():
            rows = _model(object_type).objects.filter(pk__in=hosts)
            log_automatic_tags([
                (o, [names[t] for t in hosts[o.pk][0] if t in names],
                 [names[t] for t in hosts[o.pk][1] if t in names], hosts[o.pk][2])
                for o in rows])
            n += len(hosts)
        return n


def _items(object_type: str, tags, hosts):
    from django.contrib.contenttypes.models import ContentType

    from core.models import TaggedItem

    return TaggedItem.objects.filter(
        content_type=ContentType.objects.get_for_model(_model(object_type)),
        tag__in=tags, object_id__in=hosts)


def _apply(rule, object_type: str, found: Found, tags: set, changes: _Changes, now) -> None:
    """Bring the rule's tags on the hosts it can tell of in line with ``found``."""
    column = HOSTS[object_type]
    own = {"tag_rule": rule} if isinstance(rule, TagRule) else {"compliance_rule": rule}
    keep, take_over = getattr(rule, "keep", False), getattr(rule, "take_over", False)
    hosts = set(found.wanted) | found.without
    hosts |= found.undated
    if found.claims and found.unknown:
        hosts |= set(AutomaticTag.objects.filter(
            **own, tag__in=found.claims, **{f"{column}__in": found.unknown}).values_list(
            column, flat=True))
    have = defaultdict(dict)
    for pk, host, tag in AutomaticTag.objects.filter(
            **own, **{f"{column}__in": hosts}).values_list("pk", column, "tag"):
        have[host][tag] = pk
    by_hand = set(_items(object_type, tags, hosts).filter(automatic__isnull=True).values_list(
        "object_id", "tag"))
    stays_out = exceptions(rule, object_type) if keep else set()
    new, gone, touched = [], [], set()
    for host in hosts:
        wanted = found.wanted.get(host, frozenset())
        for tag in wanted - set(have[host]):
            if (host, tag) not in by_hand:
                new.append(AutomaticTag(tenant=rule.tenant, tag_id=tag, added_at=now,
                                        **own, **{column: host}))
                touched.add((host, tag))
        for tag, pk in have[host].items():
            if host in found.unknown and tag not in found.claims and host not in found.undated:
                continue
            if tag not in wanted and (not keep or host in stays_out):
                gone.append(pk)
                touched.add((host, tag))
    AutomaticTag.objects.bulk_create(new, batch_size=1000)
    AutomaticTag.objects.filter(pk__in=gone).delete()
    if take_over:
        over = [(h, t) for h, t in by_hand if t not in found.wanted.get(h, ())
                and h not in found.unknown
                and h not in exceptions(rule, object_type)]
        _untag(object_type, over)
        for host, tag in over:
            changes.remove((object_type, host), tag, rule.name)
    _sync(rule.tenant, object_type, touched, changes, rule.name)


def _untag(object_type: str, pairs) -> None:
    by_tag = defaultdict(list)
    for host, tag in pairs:
        by_tag[tag].append(host)
    for tag, hosts in by_tag.items():
        _items(object_type, [tag], hosts).delete()


def note(rows) -> dict:
    """``TaggedItem.automatic`` from the :class:`AutomaticTag` rows of one tag."""
    rows = sorted(rows, key=lambda r: r.added_at)
    return {"since": rows[0].added_at.isoformat(), "rules": [
        {"id": str((r.tag_rule or r.compliance_rule).pk),
         "name": (r.tag_rule or r.compliance_rule).name,
         "kind": "tag_rule" if r.tag_rule_id else "compliance_rule"} for r in rows]}


def _sync(tenant, object_type: str, pairs, changes: _Changes, rule_name: str) -> None:
    """Make the tags of ``pairs`` (host, tag) say what the rows say: there with the
    rules that want it, or gone with the last of them."""
    from django.contrib.contenttypes.models import ContentType

    from core.models import TaggedItem

    if not pairs:
        return
    column = HOSTS[object_type]
    hosts, tags = {h for h, _t in pairs}, {t for _h, t in pairs}
    want = defaultdict(list)
    for row in AutomaticTag.objects.filter(
            tenant=tenant, tag__in=tags, **{f"{column}__in": hosts}).select_related(
            "tag_rule", "compliance_rule"):
        want[getattr(row, column), row.tag_id].append(row)
    have = {(i.object_id, i.tag_id): i for i in _items(object_type, tags, hosts)}
    ct = ContentType.objects.get_for_model(_model(object_type))
    new, moved, gone = [], [], []
    for pair in pairs:
        item, rows = have.get(pair), want.get(pair)
        key = (object_type, pair[0])
        if rows and item is None:
            new.append(TaggedItem(content_type=ct, object_id=pair[0], tag_id=pair[1],
                                  automatic=note(rows)))
            changes.add(key, pair[1], rule_name)
        elif rows and item.automatic is not None:
            text = note(rows)
            if item.automatic != text:
                item.automatic = text
                moved.append(item)
        elif not rows and item is not None and item.automatic is not None:
            gone.append(item.pk)
            changes.remove(key, pair[1], rule_name)
    TaggedItem.objects.bulk_create(new, batch_size=1000)
    TaggedItem.objects.bulk_update(moved, ["automatic"], batch_size=1000)
    TaggedItem.objects.filter(pk__in=gone).delete()


def trim(rule) -> None:
    """Take back what the rule set and no longer names: a tag, or an object type."""
    is_tag_rule = isinstance(rule, TagRule)
    tags = {t.pk for s in rule.steps.all() for t in s.tags.all()} if is_tag_rule \
        else {t.pk for t in _sets(rule)}
    types = rule.object_types if is_tag_rule else rule.types
    out = ~Q(tag__in=tags)
    for object_type, column in HOSTS.items():
        if object_type not in types:
            out |= Q(**{f"{column}__isnull": False})
    release(rule, only=out)


def release(rule, *, keep: bool = False, only: Q | None = None) -> None:
    """The rule is off or going: its tags go too, or stay as tags set by hand."""
    from core.models import TaggedItem

    own = {"tag_rule": rule} if isinstance(rule, TagRule) else {"compliance_rule": rule}
    if not AutomaticTag.objects.filter(only or Q(), **own).exists():
        return
    with transaction.atomic():
        _lock(rule.tenant_id)
        changes = _Changes()
        for object_type, column in HOSTS.items():
            rows = AutomaticTag.objects.filter(
                only or Q(), **own, **{f"{column}__isnull": False})
            pairs = set(rows.values_list(column, "tag"))
            rows.delete()
            if keep and pairs:
                still = set(AutomaticTag.objects.filter(
                    tenant=rule.tenant, tag__in={t for _h, t in pairs},
                    **{f"{column}__in": {h for h, _t in pairs}}).values_list(column, "tag"))
                loose = pairs - still
                TaggedItem.objects.filter(pk__in=[
                    i.pk for i in _items(object_type, {t for _h, t in loose},
                                         {h for h, _t in loose})
                    if (i.object_id, i.tag_id) in loose]).update(automatic=None)
                pairs = still & pairs
            _sync(rule.tenant, object_type, pairs, changes, rule.name)
        changes.write()


# ─── runs ────────────────────────────────────────────────────────────────────


def rules_of(tenant_id):
    """The rules that set tags in a tenant: tag rules, then compliance rules."""
    return [
        *TagRule.objects.filter(tenant=tenant_id, enabled=True).select_related(
            "tenant", "runs_as").prefetch_related("steps__tags"),
        *ComplianceRule.objects.filter(
            SETS_TAGS, tenant=tenant_id, enabled=True).distinct().select_related(
            "tenant", "fail_tags_by").prefetch_related("fail_tags", "pass_tags"),
    ]


def has_rules(tenant_id) -> bool:
    return TagRule.objects.filter(tenant=tenant_id, enabled=True).exists() \
        or ComplianceRule.objects.filter(
            SETS_TAGS, tenant=tenant_id, enabled=True).exists()


def steps_of(rule: TagRule) -> list:
    return [(s.version, [t.pk for t in s.tags.all()]) for s in rule.steps.all()]


def run(tenant_id, hosts: dict | None = None, rules=None) -> int:
    """Look at ``hosts`` (``{object type: ids}``), or at all of them. How many hosts
    got or lost a tag."""
    n = 0
    for rule in rules_of(tenant_id) if rules is None else rules:
        try:
            n += _run_rule(rule, hosts)
        except Exception:  # noqa: BLE001 - one rule must not stop the others
            log.exception("automatic tags: rule %s failed", rule.pk)
            _say(rule, "The rule could not be checked. The server log has the details.")
    return n


def _outside(rule, user, object_type: str, among) -> set | None:
    """Hosts with a tag of the rule that whoever runs it can't change any more, such as
    one that moved to another site. None when that is every host: then nothing goes,
    somebody has to save the rule again."""
    column = HOSTS[object_type]
    own = {"tag_rule": rule} if isinstance(rule, TagRule) else {"compliance_rule": rule}
    mine = reach(rule.tenant, user, object_type)
    if not mine.exists():
        return None if _model(object_type).objects.filter(tenant=rule.tenant).exists() \
            else set()
    rows = AutomaticTag.objects.filter(**own, **{f"{column}__isnull": False})
    if among is not None:
        rows = rows.filter(**{f"{column}__in": among})
    return set(rows.exclude(**{f"{column}__in": mine.order_by().values("pk")}).values_list(
        column, flat=True))


def _say(rule, error: str) -> None:
    if isinstance(rule, TagRule):
        TagRule.objects.filter(pk=rule.pk).update(
            error=error[:300], checked_at=timezone.now())


def _run_rule(rule, hosts) -> int:
    from .tag_uses import doors_of, refused

    is_tag_rule = isinstance(rule, TagRule)
    user = rule.runs_as if is_tag_rule else rule.fail_tags_by
    tags = {t for s in rule.steps.all() for t in s.tags.all()} if is_tag_rule \
        else _sets(rule)
    if not _may_set_tags(rule.tenant, user):
        _say(rule, NOBODY)
        return 0
    # Asked at every run: a permission may have started to ask for the tag in a way
    # the checks at saving don't see.
    for tag in tags:
        doors = doors_of(tag)
        if doors:
            _say(rule, refused(tag, doors))
            if AutomaticTag.objects.filter(tag=tag).exists():
                release(rule)
            return 0
    error, changes, now = "", _Changes(), timezone.now()
    with transaction.atomic():
        _lock(rule.tenant_id)
        for object_type in rule.object_types if is_tag_rule else rule.types:
            among = None if hosts is None else hosts.get(object_type)
            if object_type not in HOSTS or (hosts is not None and not among):
                continue
            found = judge(rule, object_type, steps_of(rule), among, user) if is_tag_rule \
                else judge_compliance(rule, object_type, among)
            if found.error:
                error = found.error
                continue
            stray = _outside(rule, user, object_type, among)
            if stray is None:
                error = NOBODY
                continue
            found.without |= stray
            _apply(rule, object_type, found, {t.pk for t in tags}, changes, now)
        n = changes.write()
    _say(rule, error)
    return n


# ─── what changed ────────────────────────────────────────────────────────────


def touch(tenant_id, object_type: str, pk) -> None:
    """A host changed: look at it once this is committed."""
    if tenant_id is None or object_type not in HOSTS:
        return
    at_commit("_tags_due", {(tenant_id, object_type, pk)}, flush)


def at_commit(name: str, items: set, done) -> None:
    """``done(items)`` once this is committed, in one call for all ``items`` given to the
    same ``name`` in a transaction."""
    conn = transaction.get_connection()
    if not conn.in_atomic_block:
        done(items)
        return
    # One hook for all of a transaction. A savepoint that is undone takes its hook away,
    # so a kept set only counts while its hook is still there.
    held = getattr(conn, name, None)
    if held is None or not any(entry[1] is held[1] for entry in conn.run_on_commit):
        due: set = set()

        def hook():
            done(due)

        held = (due, hook)
        setattr(conn, name, held)
        transaction.on_commit(hook, robust=True)
    held[0].update(items)


def tenants_asking(what, **which) -> set:
    """The tenants with a rule that sets tags and has a condition ``what(node)`` is true
    for."""
    rows = [*TagRule.objects.filter(enabled=True, **which).values_list("tenant", "condition"),
            *ComplianceRule.objects.filter(SETS_TAGS, enabled=True, **which).values_list(
                "tenant", "scope", "condition")]
    return {tenant for tenant, *asts in rows
            if any(what(node) for ast in asts for _p, node in leaves(ast))}


def touch_hosts(tenant_id, object_type: str, pks) -> None:
    """The same for many hosts whose interfaces, links or addresses changed. Monitoring
    says so often, so it only counts where a rule asks."""
    from .interfaces import asked_in

    if pks and asked_in(tenant_id):
        at_commit("_tags_due", {(tenant_id, object_type, pk) for pk in pks}, flush)


def flush(due) -> None:
    """Note the hosts and ask for a check, where a rule sets tags at all."""
    by_tenant = defaultdict(list)
    for tenant_id, object_type, pk in due:
        by_tenant[tenant_id].append(TagCheckDue(
            tenant_id=tenant_id, object_type=object_type, object_id=pk))
    for tenant_id, rows in by_tenant.items():
        if has_rules(tenant_id):
            TagCheckDue.objects.bulk_create(rows, ignore_conflicts=True, batch_size=1000)
            request(tenant_id)


def _waiting(tenant_id) -> str:
    return f"auto-tags-waiting:{tenant_id}"


def request(tenant_id) -> None:
    """A check of the hosts that are due, unless one is waiting already. Never raises:
    the hosts stay due, and the nightly run takes them."""
    import django_rq
    from django.core.cache import cache

    try:
        if cache.add(_waiting(tenant_id), 1, 120):
            django_rq.get_queue("low").enqueue(
                run_due, str(tenant_id), job_timeout=JOB_TIMEOUT)
    except Exception:  # noqa: BLE001
        log.exception("automatic tags: could not queue the check of %s", tenant_id)


def run_due(tenant_id: str) -> None:
    """RQ entry point: the hosts that are due."""
    from django.core.cache import cache

    # First: a host noted from here on asks for a job of its own.
    cache.delete(_waiting(tenant_id))
    with transaction.atomic():
        rows = list(TagCheckDue.objects.select_for_update(skip_locked=True).filter(
            tenant_id=tenant_id).order_by("pk")[:AT_ONCE])
        TagCheckDue.objects.filter(pk__in=[r.pk for r in rows]).delete()
    if not rows:
        return
    hosts = defaultdict(set)
    for r in rows:
        hosts[r.object_type].add(r.object_id)
    run(tenant_id, hosts)
    if len(rows) == AT_ONCE:
        request(tenant_id)


def request_rule(rule) -> None:
    """Check one rule on all hosts, after it was saved."""
    import django_rq

    kind, pk = rule._meta.model_name, str(rule.pk)

    def enqueue():
        try:
            django_rq.get_queue("default").enqueue(run_rule, kind, pk, job_timeout=JOB_TIMEOUT)
        except Exception:  # noqa: BLE001
            log.exception("automatic tags: could not queue rule %s", pk)
            if kind == "tagrule":
                _say(rule, "The background queue is not reachable.")

    transaction.on_commit(enqueue)


def run_rule(kind: str, pk: str) -> None:
    """RQ entry point: one rule, all hosts."""
    model = TagRule if kind == "tagrule" else ComplianceRule
    rule = model.objects.filter(pk=pk, enabled=True).select_related("tenant").first()
    if rule is not None:
        run(rule.tenant_id, rules=[rule])


def run_all(tenant_id: str) -> None:
    """RQ entry point: every rule, all hosts."""
    TagCheckDue.objects.filter(tenant_id=tenant_id).delete()
    run(tenant_id)


def connect() -> None:
    from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete

    from api.models import Device, InstalledSoftware, Service, VirtualMachine
    from core.models import TaggedItem
    from discovery.models import HostOsFact

    def host(sender, instance, raw=False, **kwargs):
        if not raw:
            touch(instance.tenant_id, sender._meta.model_name, instance.pk)

    def on_host(sender, instance, raw=False, **kwargs):
        if raw:
            return
        for object_type, column in HOSTS.items():
            pk = getattr(instance, column, None)
            if pk:
                touch(instance.tenant_id, object_type, pk)

    def tagged(sender, instance, action, **kwargs):
        if action.startswith("post_") and instance._meta.model_name in HOSTS:
            touch(instance.tenant_id, instance._meta.model_name, instance.pk)

    def going(sender, instance, **kwargs):
        release(instance, keep=getattr(instance, "keep", False))

    for model in (Device, VirtualMachine):
        post_save.connect(host, sender=model, weak=False,
                          dispatch_uid=f"auto-tags-{model.__name__}")
    m2m_changed.connect(tagged, sender=TaggedItem, weak=False, dispatch_uid="auto-tags-tag")
    for model in (HostOsFact, InstalledSoftware, Service):
        post_save.connect(on_host, sender=model, weak=False,
                          dispatch_uid=f"auto-tags-{model.__name__}")
        post_delete.connect(on_host, sender=model, weak=False,
                            dispatch_uid=f"auto-tags-gone-{model.__name__}")
    for model in (TagRule, ComplianceRule):
        pre_delete.connect(going, sender=model, weak=False,
                           dispatch_uid=f"auto-tags-going-{model.__name__}")
