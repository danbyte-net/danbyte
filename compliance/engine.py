"""Evaluate compliance rules against current data → violations (computed)."""
from __future__ import annotations

from contextlib import contextmanager
from functools import cached_property

from auth_api.people_scope import current as people_now
from core.expressions import compile_both, compile_q, is_unsure, leaves, may_be_unknown
from core.tags import TAGS, tags_of
from danbyte_checks import patterns

from .models import CONNECTION_CHECKS, OBJECT_TYPES, ComplianceRule

# Cap the string a regex rule is matched against. Compliance patterns are
# tenant-admin authored; each match has a deadline as well
# (danbyte_checks.patterns).
_REGEX_VALUE_CAP = 10_000

# object_type → (model, detail-route key for the SPA).
_ROUTES = {
    "prefix": "prefixes",
    "ipaddress": "ips",
    "device": "devices",
    "vlan": "vlans",
    "vrf": "vrfs",
    "site": "sites",
    "virtualmachine": "virtual-machines",
}


def _models():
    from api.models import VLAN, VRF, Device, IPAddress, Prefix, Site, VirtualMachine

    return {
        "prefix": Prefix,
        "ipaddress": IPAddress,
        "device": Device,
        "vlan": VLAN,
        "vrf": VRF,
        "site": Site,
        "virtualmachine": VirtualMachine,
    }


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _eol_violates(rule: ComplianceRule, obj, eol_cfg) -> bool:
    """An ``eol_status`` rule (#8) on the object's platform. While the feature
    is off there is no end-of-life data to judge, so nothing fails."""
    from .eol import mapping_of, status_of

    if eol_cfg is None or not eol_cfg.enabled:
        return False
    status = status_of(mapping_of(getattr(obj, "platform", None)), eol_cfg.warning_days)
    failing = {"eol": ("eol",), "ending": ("ending", "eol"),
               "unknown": ("unknown",)}.get(rule.eol_fail_on, ())
    if status in failing:
        return True
    if rule.include_software and rule.eol_fail_on in ("eol", "ending"):
        return any(s in failing for s in _software_statuses(obj, eol_cfg))
    return False


def _software_statuses(obj, eol_cfg) -> list[str]:
    """The end-of-life status of each application installed on ``obj``
    (#436): dates entered on the install win, else its mapping. Read from the
    prefetch when the caller made one."""
    from .eol import date_status, effective_dates

    out = []
    for sw in obj.installed_software.all():
        e = effective_dates(sw.release_date, sw.end_of_support, sw.eol_mapping, True)
        out.append(date_status(e.end, eol_cfg.warning_days, eol_reached=e.eol_reached))
    return out


def _software_detail(rule: ComplianceRule, obj, cfg=None) -> str:
    """The installs that fail an ``eol_status`` rule with ``include_software``."""
    from .eol import date_status, effective_dates, load_config

    cfg = cfg or load_config()
    failing = ("eol",) if rule.eol_fail_on == "eol" else ("ending", "eol")
    names = []
    for sw in obj.installed_software.all():
        e = effective_dates(sw.release_date, sw.end_of_support, sw.eol_mapping, True)
        if date_status(e.end, cfg.warning_days, eol_reached=e.eol_reached) in failing:
            names.append(str(sw))
    return ", ".join(sorted(names))


def _coverage_violates(rule: ComplianceRule, obj, tag_slugs, warning_days) -> bool:
    """A ``coverage`` rule (#421) on a device's support coverage. A rule with
    a tag judges only the devices that carry it."""
    from api.support_coverage import device_end, status_for

    if rule.tag and rule.tag not in tag_slugs:
        return False
    status = status_for(device_end(obj), warning_days)
    if rule.coverage_fail_on == "expired":
        return status in ("expired", "none")
    if rule.coverage_fail_on == "expiring":
        return status in ("expiring", "expired", "none")
    if rule.coverage_fail_on == "lapsed":
        return status == "expired"
    return False


def _software_target_violates(rule: ComplianceRule, obj) -> bool:
    """A ``software_target`` rule (#395): the object's software version
    against its target (``api.software_target``). No target is nothing to judge; a blank
    version fails only with ``fail_on_unknown``."""
    from api.software_target import target_of

    target = target_of(obj)
    if not target:
        return False
    version = getattr(obj, "software_version", "") or ""
    if not version:
        return rule.fail_on_unknown
    return version != target


def detail_for(rule: ComplianceRule, obj, eol_cfg=None, vuln=None, may_view=None) -> str:
    """A one-line reason for a violation, where the check has one."""
    if rule.check_type == "vulnerabilities":
        from .vuln_rule import VulnIndex

        return (vuln or VulnIndex(obj.tenant_id, hosts=[obj.pk])).detail(rule, obj)
    if rule.check_type == "software_target":
        from api.software_target import describe

        return describe(obj)
    if (rule.check_type == "eol_status" and rule.include_software
            and rule.eol_fail_on in ("eol", "ending")):
        return _software_detail(rule, obj, eol_cfg)
    if rule.check_type == "expression" and _has_nodes(rule):
        return found_details(
            rule.tenant, [(rule, obj._meta.model_name, obj.pk)], may_view).get(
            (rule.id, str(obj.pk)), "")
    return ""


def found_details(tenant, pairs, may_view=None) -> dict:
    """``{(rule id, object id): what the host has}`` for the pairs of rules that ask
    it: a few queries per rule and type, however many hosts. ``may_view(slug)`` leaves
    out what the reader may not see on a host."""
    from .subjects import found, may_ask

    todo: dict = {}
    for rule, object_type, pk in pairs:
        if rule.check_type == "expression":
            todo.setdefault((rule, object_type), []).append(pk)
    out = {}
    for (rule, object_type), pks in todo.items():
        nodes = [n for n in _has_nodes(rule)
                 if may_view is None or may_ask(n, may_view, [object_type])]
        if nodes and object_type in ("device", "virtualmachine"):
            out |= {(rule.id, str(pk)): text
                    for pk, text in found(tenant, object_type, nodes, pks).items()}
    return out


def _link(rule: ComplianceRule, object_type: str, obj) -> str:
    """Where a violation's fix is looked up, for checks that have such a
    page: a vulnerabilities rule links to the object's vulnerabilities."""
    if rule.check_type == "vulnerabilities":
        from .vuln_rule import link_for

        return link_for(object_type, obj)
    if rule.check_type in CONNECTION_CHECKS:
        from .connections import link_for

        return link_for(rule, obj.pk)
    if rule.check_type == "config":
        return f"/devices/{obj.pk}/compliance" if object_type == "device" \
            else f"/compliance/{object_type}/{obj.pk}"
    if rule.check_type == "expression" and _has_nodes(rule) \
            and object_type in ("device", "virtualmachine"):
        from .subjects import link

        return link(object_type, obj.pk, _has_nodes(rule))
    return ""


def _needs_tags(rule: ComplianceRule) -> bool:
    return rule.check_type == "required_tag" or (
        rule.check_type == "coverage" and bool(rule.tag)
    )


def _violates(rule: ComplianceRule, obj, tag_slugs, eol_cfg=None,
              coverage_days=None, vuln=None) -> bool:
    ct = rule.check_type
    if ct == "vulnerabilities":
        return vuln is not None and vuln.fails(rule, obj)
    if ct == "eol_status":
        return _eol_violates(rule, obj, eol_cfg)
    if ct == "coverage":
        if coverage_days is None:
            return False
        return _coverage_violates(rule, obj, tag_slugs, coverage_days)
    if ct == "software_target":
        return _software_target_violates(rule, obj)
    if ct == "required_tag":
        return rule.tag not in tag_slugs
    if ct == "required_cf":
        cf = getattr(obj, "custom_fields", {}) or {}
        return _empty(cf.get(rule.cf_key))
    value = getattr(obj, rule.field, None)
    if ct == "required":
        return _empty(value)
    if ct == "forbidden":
        return not _empty(value)
    if ct == "regex":
        if _empty(value):
            return False  # presence is a separate (required) check
        try:
            return patterns.compile(rule.pattern).search(
                str(value)[:_REGEX_VALUE_CAP]) is None
        except patterns.PatternError:
            return False
    return False


#: Each rule's query runs under this statement timeout. A rule that runs
#: out of it shows an error instead of passing.
RULE_TIMEOUT_MS = 5000

#: A scan judges every single-field and computed check of a type at once.
SCAN_TIMEOUT_MS = 20_000

#: Violations listed per run (the counts are whole past it).
LIST_CAP = 5000

#: Objects read whole for a single-field check on something that is no
#: database column (a computed property): those load one object each, so the
#: check stops here and its result says so (``judged``).
OBJECT_CAP = 5000


def type_label(types) -> str:
    return ", ".join(OBJECT_TYPES.get(t, t) for t in types)


class Plan:
    """What an evaluation reads once for all its rules: the field registry,
    which referenced rows still exist in the tenant (one query per catalog),
    and the profile tree for "has profile P" to include P's children."""

    def __init__(self, tenant, rules, hosts=None):
        """``hosts``: the devices and VMs that will be judged, when that is
        only a few (``compliance.whatif``)."""
        from .fields import REF_MODELS, Registry, ref_model

        self.tenant = tenant
        self.hosts = hosts
        self.registry = Registry(tenant)
        self._children = None
        wanted: dict[str, set[str]] = {}
        for rule in rules:
            for ref, value in self._refs(rule):
                wanted.setdefault(ref, set()).add(value)
            if rule.check_type == "uplinks":
                wanted.setdefault("devicerole", set()).update(rule.uplink_roles or ())
        self.existing: dict[str, set[str]] = {}
        for ref, ids in wanted.items():
            model = ref_model(ref)
            ids = [i for i in ids if valid_pk(model, i)]
            qs = model.objects.filter(pk__in=ids)
            if REF_MODELS[ref].shared_null_tenant:
                from django.db.models import Q

                qs = qs.filter(Q(tenant=tenant) | Q(tenant__isnull=True))
            else:
                qs = qs.filter(tenant=tenant)
            self.existing[ref] = {str(pk) for pk in qs.values_list("pk", flat=True)}

    def asts(self, rule):
        out = []
        if rule.scope:
            out.append(rule.scope)
        if rule.check_type == "expression" and rule.condition:
            out.append(rule.condition)
        return out

    def _refs(self, rule):
        from .fields import refs_of

        union = self.registry.union(rule.types)
        for ast in self.asts(rule):
            for _path, node in leaves(ast):
                hit = union.get(node.get("field"))
                if hit:
                    for ref, value, _sub in refs_of(node, hit[0]):
                        yield ref, value

    def error(self, rule) -> str | None:
        """Why the rule cannot be judged ("Broken"), or None. A reference
        that no longer exists never reads as "matches nothing": the rule
        would pass silently."""
        from .fields import REF_MODELS

        if rule.check_type == "expression" and not rule.condition:
            return "The rule has no conditions."
        if rule.check_type == "uplinks":
            roles = rule.uplink_roles or ()
            if not roles:
                return "The rule names no uplink role."
            if any(r not in self.existing.get("devicerole", ()) for r in roles):
                return "A referenced device role no longer exists."
        union = self.registry.union(rule.types)
        for ast in self.asts(rule):
            for _path, node in leaves(ast):
                key = node.get("field")
                if key not in union:
                    return f"The field {key} no longer exists on these object types."
        for ref, value in self._refs(rule):
            if value not in self.existing.get(ref, ()):
                return f"A referenced {REF_MODELS[ref].noun} no longer exists."
        return None

    @cached_property
    def eol(self):
        from .eol import load_config

        return load_config()

    @cached_property
    def coverage_days(self) -> int:
        from core.effective_settings import coverage_warning_days

        return coverage_warning_days(self.tenant)

    @cached_property
    def vuln(self):
        from .vuln_rule import VulnIndex

        return VulnIndex(self.tenant, hosts=self.hosts)

    @cached_property
    def _has_eol_data(self) -> bool:
        from .models import EolMapping

        return EolMapping.objects.filter(
            tenant=self.tenant, platform__isnull=False, synced_at__isnull=False
        ).exists()

    @cached_property
    def _has_vuln_data(self) -> bool:
        from vulnerabilities.models import Cve

        return Cve.objects.exists()

    @cached_property
    def _has_coverage(self) -> bool:
        from api.models import Device, SupportCoverage

        return (
            SupportCoverage.objects.filter(tenant=self.tenant).exists()
            or Device.objects.filter(tenant=self.tenant, warranty_end__isnull=False).exists()
        )

    def not_checked(self, rule) -> str | None:
        """Why there is nothing to judge ``rule`` on, or None. Such a rule
        neither passes nor fails."""
        if rule.check_type == "config":
            from .config_rules import WAITING
            from .config_rules import spec_of as config_spec

            if rule._state.adding or rule.enabled and rule.checked_spec != config_spec(rule):
                return WAITING
            return None if rule.enabled else "The rule is off"
        if rule.check_type in CONNECTION_CHECKS and not rule._state.adding:
            from .connections import spec_of

            if rule.checked_spec != spec_of(rule):
                return "Waiting for the first check" if rule.enabled else "The rule is off"
        if rule.check_type == "eol_status":
            if not self.eol.enabled:
                return "End-of-life data is off"
            if rule.eol_fail_on != "unknown" and not rule.include_software \
                    and not self._has_eol_data:
                return "No platform has end-of-life data yet"
        elif rule.check_type == "vulnerabilities":
            if not self.vuln.on:
                return "Vulnerability data is off"
            if not self._has_vuln_data:
                return "No vulnerability data yet"
        elif rule.check_type == "coverage" and rule.coverage_fail_on == "lapsed":
            if not self._has_coverage:
                return "No support contracts or warranties yet"
        return None

    def expand(self, ref: str, ids: list) -> list:
        if ref != "deviceprofile":
            return ids
        if self._children is None:
            from profiles.models import DeviceProfile

            self._children = {}
            for pk, parent in DeviceProfile.objects.filter(tenant=self.tenant).values_list(
                "id", "parent_id"
            ):
                if parent is not None:
                    self._children.setdefault(str(parent), []).append(str(pk))
        out, todo = [], [str(i) for i in ids]
        while todo:
            pk = todo.pop()
            if pk in out:
                continue
            out.append(pk)
            todo.extend(self._children.get(pk, ()))
        return out

    def q(self, ast, rule, object_type):
        return compile_q(ast, self.registry.field_on(object_type), object_type, self.expand)

    def scope_q(self, rule, object_type):
        return self.q(rule.scope, rule, object_type) if rule.scope else None

    def condition_q(self, rule, object_type):
        return self.q(rule.condition, rule, object_type)

    def both(self, ast, object_type, settle=None):
        """``ast`` as ``(true, false)`` conditions; a row in neither is unknown."""
        return compile_both(
            ast, self.registry.field_on(object_type), object_type,
            _models()[object_type].objects.filter(tenant=self.tenant), self.expand, settle)

    def split(self, rule, object_type, base):
        """``(failing, unknown)`` rows of ``base`` under a condition rule. ``unknown``
        is None for a rule that asks nothing a host may have to be read for."""
        if not asks_hosts(rule):
            return _failing_qs(base, self.scope_q(rule, object_type),
                               self.condition_q(rule, object_type)), None
        inside, outside = self.both(rule.scope, object_type)
        passes, fails = self.both(rule.condition, object_type)
        judged = base.filter(inside).filter(passes | fails)
        return (base.filter(inside).filter(fails),
                base.exclude(pk__in=judged.order_by().values("pk")).exclude(
                    pk__in=base.filter(outside).order_by().values("pk")))


def asks_hosts(rule) -> bool:
    """Whether a condition rule asks what a host has (``compliance.installed``): then
    a host nobody read neither passes nor fails."""
    return rule.check_type == "expression" and (
        may_be_unknown(rule.condition) or may_be_unknown(rule.scope))


def _has_nodes(rule) -> list[dict]:
    return [node for _path, node in leaves(rule.condition) if is_unsure(node)]


def why_not_read(tenant, object_type: str, rule, hosts, may_view) -> dict:
    """``{host id: why the rule can't tell of it}``, for what the reader may see."""
    from .subjects import may_ask, why_not

    nodes = [node for ast in (rule.scope, rule.condition) for _path, node in leaves(ast)
             if is_unsure(node) and may_ask(node, may_view, [object_type])]
    return why_not(tenant, object_type, nodes, hosts)


def valid_pk(model, value) -> bool:
    """Is ``value`` shaped like ``model``'s primary key? Tags count from 1;
    every other catalog has a UUID."""
    import uuid

    from django.db import models as m

    if isinstance(model._meta.pk, m.UUIDField):
        try:
            uuid.UUID(str(value))
        except ValueError:
            return False
        return True
    return str(value).isdecimal()


@contextmanager
def statement_timeout(ms: int = RULE_TIMEOUT_MS):
    """Run the block in a savepoint whose statements stop after ``ms``. The
    previous timeout is put back when the block ends, so a caller already
    inside a transaction keeps its own."""
    from django.db import connection, transaction

    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT current_setting('statement_timeout')")
            previous = cur.fetchone()[0]
            cur.execute("SELECT set_config('statement_timeout', %s, true)", [f"{int(ms)}ms"])
        yield
        with connection.cursor() as cur:
            cur.execute("SELECT set_config('statement_timeout', %s, true)", [previous])


def _query_error(exc) -> str:
    from .installed import TooBroad

    if isinstance(exc, TooBroad):
        return str(exc)
    text = str(exc).lower()
    if "statement timeout" in text or "canceling statement" in text:
        return "The rule took too long to evaluate."
    return "The rule could not be evaluated."


def _failing_qs(base, scope_q, cond_q):
    """The rows in scope that fail the conditions: a NOT IN on the passing
    rows' ids, so a NULL never reads as passing."""
    qs = base.filter(scope_q) if scope_q is not None else base
    return qs.exclude(pk__in=base.filter(cond_q).values("pk"))


def failing_for_object(plan: Plan, rules, object_type: str, obj) -> tuple[set, set]:
    """For one object: the ids of the expression rules it fails and of the
    scoped rules it is out of scope of, read in one query."""
    from django.db.models import BooleanField, Case, Value, When

    exprs = {}
    for i, rule in enumerate(rules):
        if plan.error(rule):
            continue
        scope_q = plan.scope_q(rule, object_type)
        if asks_hosts(rule):
            continue
        if rule.check_type == "expression":
            fails = Case(
                When(plan.condition_q(rule, object_type), then=Value(False)),
                default=Value(True), output_field=BooleanField(),
            )
            exprs[f"f{i}"] = (
                Case(When(scope_q, then=fails), default=Value(False),
                     output_field=BooleanField())
                if scope_q is not None else fails
            )
        elif scope_q is not None:
            exprs[f"s{i}"] = Case(When(scope_q, then=Value(True)), default=Value(False),
                                  output_field=BooleanField())
    base = type(obj).objects.filter(pk=obj.pk)
    found = {r.id for r in rules if asks_hosts(r) and not plan.error(r)
             and plan.split(r, object_type, base)[0].exists()}
    if not exprs:
        return found, set()
    row = type(obj).objects.filter(pk=obj.pk).values(**exprs).first() or {}
    failed = found | {rules[int(k[1:])].id for k, v in row.items() if k[0] == "f" and v}
    outside = {rules[int(k[1:])].id for k, v in row.items() if k[0] == "s" and not v}
    return failed, outside


def evaluate_for_object(tenant, object_type: str, obj) -> list[ComplianceRule]:
    """The enabled rules covering ``object_type`` that ``obj`` currently fails.

    Single-object companion to :func:`evaluate` - powers the per-device
    compliance status endpoint without scanning the whole tenant. One rule
    fails one object at most once, so the failed rules *are* the violations.
    The condition rules and every scope are answered in one query; a rule
    that cannot be judged (Broken) is left out.
    """
    from django.db.models import Q

    rules = list(
        ComplianceRule.objects.filter(tenant=tenant, enabled=True).filter(
            Q(object_types__contains=[object_type])
            | Q(object_types=[], object_type=object_type)
        )
    )
    plan = Plan(tenant, rules)
    failed_expr, outside = failing_for_object(plan, rules, object_type, obj)
    stored = _stored_states(rules, obj.pk) | {
        rule.id: s.state for rule, s in config_seen_for(plan, rules, object_type, obj)}
    tag_slugs: set[str] | None = None
    vuln = None
    failed = []
    for rule in rules:
        if plan.error(rule) or rule.id in outside or plan.not_checked(rule):
            continue
        if rule.check_type in (*CONNECTION_CHECKS, "config"):
            if stored.get(rule.id) == "failed":
                failed.append(rule)
            continue
        if rule.check_type == "expression":
            if rule.id in failed_expr:
                failed.append(rule)
            continue
        if _needs_tags(rule) and tag_slugs is None:
            tag_slugs = {t.slug for t in tags_of(obj)}
        if rule.check_type == "vulnerabilities" and vuln is None:
            from .vuln_rule import VulnIndex

            vuln = VulnIndex(tenant, hosts=[obj.pk])
        if _violates(rule, obj, tag_slugs or set(),
                     plan.eol if rule.check_type == "eol_status" else None,
                     plan.coverage_days if rule.check_type == "coverage" else None, vuln):
            failed.append(rule)
    return failed


def config_seen_for(plan, rules, object_type: str, obj) -> list[tuple]:
    """``(rule, config_rules.Seen)`` of the configuration rules among ``rules`` that have
    ``obj`` in their scope."""
    from .config_rules import seen

    mine = [r for r in rules if r.check_type == "config" and object_type in r.types
            and not plan.error(r) and not plan.not_checked(r)]
    base = type(obj).objects.filter(pk=obj.pk)
    inside = []
    for rule in mine:
        q = plan.scope_q(rule, object_type)
        if q is None or base.filter(q).exists():
            inside.append((rule, object_type, obj.pk))
    found = seen(plan.tenant, inside)
    return [(rule, found[rule.pk, pk]) for rule, _t, pk in inside]


def config_not_known_for(tenant, object_type: str, obj) -> list[tuple]:
    """``(rule, why)`` of the enabled configuration rules that nobody knows of ``obj``."""
    from .config_match import UNKNOWN

    rules = list(ComplianceRule.objects.filter(
        tenant=tenant, enabled=True, check_type="config").order_by("name"))
    return [(rule, s.why) for rule, s in config_seen_for(
        Plan(tenant, rules), rules, object_type, obj) if s.state == UNKNOWN]


def not_read_for(tenant, object_type: str, obj) -> list[ComplianceRule]:
    """The enabled rules that ask what a host has and can't tell of ``obj``: it was
    not read or scanned lately."""
    from django.db.models import Q

    rules = [r for r in ComplianceRule.objects.filter(
        tenant=tenant, enabled=True, check_type="expression").filter(
        Q(object_types__contains=[object_type]) | Q(object_types=[], object_type=object_type))
        if asks_hosts(r)]
    plan = Plan(tenant, rules)
    base = type(obj).objects.filter(pk=obj.pk)
    return [r for r in rules
            if not plan.error(r) and plan.split(r, object_type, base)[1].exists()]


def _stored_states(rules, object_id) -> dict:
    """``{rule id: state}`` the last run left for one object."""
    from .models import ComplianceResult

    ids = [r.id for r in rules if r.check_type in CONNECTION_CHECKS]
    return dict(ComplianceResult.objects.filter(
        rule__in=ids, object_id=object_id).values_list("rule_id", "state")) if ids else {}


def connection_results_for(tenant, object_id, state: str) -> list[tuple]:
    """``(rule, facts)`` of the enabled connection rules whose current result
    for one object is ``state``."""
    from .models import ComplianceResult

    rows = [
        (r.rule, r.facts) for r in ComplianceResult.objects.filter(
            tenant=tenant, object_id=object_id, state=state, rule__enabled=True,
            rule__check_type__in=CONNECTION_CHECKS,
        ).select_related("rule").order_by("rule__name")
    ]
    plan = Plan(tenant, [rule for rule, _f in rows])
    return [(rule, facts) for rule, facts in rows
            if not plan.error(rule) and not plan.not_checked(rule)]


def not_checked_for(tenant, object_type: str) -> list[tuple[ComplianceRule, str]]:
    """The enabled rules covering ``object_type`` that have nothing to judge
    on, with the reason."""
    from django.db.models import Q

    rules = list(
        ComplianceRule.objects.filter(
            tenant=tenant, enabled=True,
            check_type__in=("eol_status", "vulnerabilities", "coverage", "config",
                            *CONNECTION_CHECKS),
        ).filter(
            Q(object_types__contains=[object_type])
            | Q(object_types=[], object_type=object_type)
        ).order_by("name")
    )
    plan = Plan(tenant, rules)
    out = [(r, plan.not_checked(r)) for r in rules if not plan.error(r)]
    return [(r, why) for r, why in out if why]


#: Triage states a violation can be in.
OPEN, ACKNOWLEDGED, SNOOZED = "open", "acknowledged", "snoozed"

_OPEN_TRIAGE = {
    "state": OPEN,
    "acknowledged_at": None,
    "acknowledged_by": "",
    "acknowledged_until": None,
    "snoozed_until": None,
    "note": "",
}


def _triage_rows(tenant) -> list:
    from .models import ComplianceTriage

    return list(
        ComplianceTriage.objects.filter(tenant=tenant).select_related("acknowledged_by")
    )


def triage_index(tenant, now=None, rows=None) -> dict[tuple[str, str], dict]:
    """``{(rule id, object id): triage fields}`` for the tenant, in one query
    (none when the ``rows`` are given).

    Acknowledged wins over snoozed; one whose end date has passed reads as
    open, though the row (and its note) stays until someone clears it."""
    from django.utils import timezone

    now = now or timezone.now()
    out = {}
    for t in _triage_rows(tenant) if rows is None else rows:
        snoozed = t.snoozed_until is not None and t.snoozed_until > now
        acked = t.acknowledged_at is not None and (
            t.acknowledged_until is None or t.acknowledged_until > now
        )
        state = ACKNOWLEDGED if acked else SNOOZED if snoozed else OPEN
        out[(str(t.rule_id), str(t.object_id))] = {
            "state": state,
            "acknowledged_at": t.acknowledged_at.isoformat() if acked else None,
            "acknowledged_by": (
                people_now().username(t.acknowledged_by) if acked and t.acknowledged_by else ""
            ),
            "acknowledged_until": (
                t.acknowledged_until.isoformat() if acked and t.acknowledged_until else None
            ),
            "snoozed_until": t.snoozed_until.isoformat() if snoozed else None,
            "note": t.note,
        }
    return out


#: The name the change log and the journal give an acknowledgement the
#: evaluation cleared.
CLEARED_BY = "Compliance"


def _snoozed(t, now) -> bool:
    return t.snoozed_until is not None and t.snoozed_until > now


def clear_passed_acknowledgements(tenant, passed: list[tuple]) -> int:
    """Clear the acknowledgement of each ``(triage row, rule, object)`` whose
    object no longer fails the rule: an acknowledgement covers one occurrence
    of a violation, not the next. A row still snoozed keeps its snooze and
    its note; any other row goes.

    A fixed number of queries however many rows: one locking read, one
    delete, one update, one change-log write and one journal write, plus one
    read per object type whose site is more than one hop away. A row changed
    since it was read, or one another evaluation is clearing, is left alone.
    Returns how many rows were cleared."""
    from django.db import transaction
    from django.db.models import prefetch_related_objects
    from django.utils import timezone

    from audit.bulk import _entry
    from audit.context import current_request_id
    from audit.models import ChangeAction, ChangeLogEntry, JournalEntry, JournalKind
    from audit.signals import _field_dict, _ser
    from audit.site_capture import entry_site_id
    from auth_api.site_paths import alternatives, site_path_for

    from .models import ComplianceTriage

    if not passed:
        return 0
    seen = {row.pk: row.acknowledged_at for row, _rule, _obj in passed}
    now = timezone.now()
    rid = current_request_id()
    with transaction.atomic():
        live = {
            t.pk: t
            for t in ComplianceTriage.objects.select_for_update(skip_locked=True).filter(
                tenant=tenant, pk__in=list(seen), acknowledged_at__isnull=False
            )
            if t.acknowledged_at == seen[t.pk]
        }
        todo = [(live[row.pk], rule, obj) for row, rule, obj in passed if row.pk in live]
        if not todo:
            return 0
        # The rows' rule and tenant, and the objects' tenant, are in hand: the
        # reprs and the site lookups below read them without a query per row.
        for t, rule, obj in todo:
            t.rule = rule
            t.tenant = tenant
            if getattr(obj, "tenant_id", None) == tenant.pk:
                obj.tenant = tenant
        drop = [t for t, _r, _o in todo if not _snoozed(t, now)]
        keep = [t for t, _r, _o in todo if _snoozed(t, now)]

        log = []
        for t in drop:
            entry = _entry(t, ChangeAction.DELETE, {}, None, rid)
            entry.pre_change = _field_dict(t)
            log.append(entry)
        for t in keep:
            pre = _field_dict(t)
            changes = {
                "acknowledged_at": {"old": _ser(t.acknowledged_at), "new": None},
                "acknowledged_by": {"old": _ser(t.acknowledged_by_id), "new": None},
            }
            if t.acknowledged_until is not None:
                changes["acknowledged_until"] = {"old": _ser(t.acknowledged_until), "new": None}
            t.acknowledged_at = None
            t.acknowledged_by_id = None
            t.acknowledged_until = None
            entry = _entry(t, ChangeAction.UPDATE, changes, None, rid)
            entry.pre_change = pre
            entry.post_change = _field_dict(t)
            log.append(entry)
        for entry in log:
            entry.user_name = CLEARED_BY
            entry.via = "system"

        # Logged above as the system's change. The delete is one statement
        # with no per-row signals: they would log it again under whoever
        # asked, and look up webhooks once per row. Nothing references a
        # triage row, so there is no cascade to collect.
        if drop:
            ComplianceTriage.objects.filter(pk__in=[t.pk for t in drop])._raw_delete(
                using=ComplianceTriage.objects.db
            )
        if keep:
            ComplianceTriage.objects.filter(pk__in=[t.pk for t in keep]).update(
                acknowledged_at=None, acknowledged_by=None, acknowledged_until=None,
                updated_at=now,
            )
        ChangeLogEntry.objects.bulk_create(log)

        # The objects' sites for their notes: one read per type whose path
        # walks through another row (an address's prefix), none otherwise.
        by_model: dict = {}
        for _t, _r, obj in todo:
            by_model.setdefault(type(obj), []).append(obj)
        for model, objs in by_model.items():
            path = site_path_for(model._meta.model_name, tenant) or ""
            hops = {"__".join(a.split("__")[:-1]) for a in alternatives(path)} - {""}
            if path and path != "id" and hops:
                prefetch_related_objects(objs, *sorted(hops))

        journal = []
        per_rule: dict = {}
        for _t, rule, obj in todo:
            per_rule.setdefault(rule, []).append(str(obj)[:120])
            journal.append(JournalEntry(
                tenant=tenant, author_name=CLEARED_BY,
                object_type=obj._meta.label_lower, object_id=str(obj.pk),
                object_site_id=entry_site_id(obj), kind=JournalKind.INFO,
                comments=f"Cleared: the object passed {rule.name}, so its "
                         "acknowledgement is removed.",
            ))
        for rule, names in per_rule.items():
            shown = ", ".join(names[:20])
            if len(names) > 20:
                shown += f" and {len(names) - 20} more"
            plural = "s" if len(names) != 1 else ""
            journal.append(JournalEntry(
                tenant=tenant, author_name=CLEARED_BY,
                object_type="compliance.compliancerule", object_id=str(rule.pk),
                kind=JournalKind.INFO,
                comments=f"Cleared: {len(names)} acknowledged object{plural} passed, "
                         f"so the acknowledgement is removed: {shown}.",
            ))
        JournalEntry.objects.bulk_create(journal)
    return len(todo)


def _site_of(object_type: str, obj) -> tuple[str | None, str]:
    """The site a violation's object belongs to, for the Site facet."""
    if object_type == "site":
        return str(obj.pk), str(obj)
    site_id = getattr(obj, "site_id", None)
    if site_id is None:
        return None, ""
    return str(site_id), str(obj.site)


def _row_qs(qs, model, object_type):
    """Tags ride every listed row (the Violations tab facets on them), and
    the site when the type has one."""
    qs = qs.prefetch_related(TAGS)
    if object_type != "site" and any(f.name == "site" for f in model._meta.get_fields()):
        qs = qs.select_related("site")
    return qs


def _listing_qs(model, object_type, rules):
    """The rows a run lists, with what their details name (:func:`detail_for`)
    joined."""
    qs = _row_qs(model.objects.all(), model, object_type)
    if any(r.check_type == "eol_status" and r.include_software for r in rules):
        qs = qs.prefetch_related("installed_software__eol_mapping",
                                 "installed_software__application")
    if any(r.check_type == "software_target" for r in rules):
        from api.software_target import annotate

        qs = annotate(qs)
    return qs


# ─── The scan: single-field and computed checks ──────────────────────────────

_FIELD_CHECKS = ("required", "forbidden", "regex")


class _Installed(list):
    """A host's installed software, read like the relation."""

    def all(self):
        return self


class _Row:
    """One row of a scan: just the columns its checks read, under the names
    :func:`_violates` reads them by on the model."""

    platform = None
    device_type = None
    device_type_id = None
    installed_software = _Installed()

    def __init__(self, meta, names, values):
        self._meta = meta
        self.__dict__.update(zip(names, values, strict=True))


def _column(model, rule) -> str | None:
    """The column a single-field check reads, or None when only a whole
    object can answer: a computed property, or a pattern on a relation (it
    matches the related object's name)."""
    from django.core.exceptions import FieldDoesNotExist

    try:
        field = model._meta.get_field(rule.field)
    except FieldDoesNotExist:
        return None
    if not getattr(field, "concrete", False) or field.many_to_many:
        return None
    if field.is_relation and rule.check_type == "regex" and rule.field != field.attname:
        return None
    return field.attname


def _scan(plan, object_type: str, base, rules, cap: int | None = None):
    """The rules of one type that are not SQL conditions, over every row of
    ``base``: ``(failing, judged)`` with ``failing`` ``{rule id: [pk]}`` and
    ``judged`` ``{rule id: {pk}}`` for a rule that did not get through them
    all (absent = every row was judged).

    One query reads the columns the checks need - a rule's scope is one more
    column - however many rules there are and however many rows, plus one per
    kind of related data (tags, platforms, installs, matches)."""
    from django.db.models import BooleanField, ExpressionWrapper

    model = base.model
    failing: dict = {rule.id: [] for rule in rules}
    judged: dict = {}

    in_scope = {}
    for i, rule in enumerate(rules):
        scope_q = plan.scope_q(rule, object_type)
        if scope_q is not None:
            in_scope[rule.id] = f"_in_scope_{i}"
            base = base.annotate(**{in_scope[rule.id]: ExpressionWrapper(
                scope_q, output_field=BooleanField()
            )})
    whole = [r for r in rules if r.check_type in _FIELD_CHECKS and _column(model, r) is None]
    light = [r for r in rules if r not in whole]
    checks = {r.check_type for r in light}
    tags = _tag_slugs(model, base, {r.tag for r in light if _needs_tags(r)})
    eol_cfg = plan.eol if "eol_status" in checks else None
    coverage_days = plan.coverage_days if "coverage" in checks else None
    vuln = plan.vuln if "vulnerabilities" in checks else None

    def judge(obj, some, tag_slugs):
        for rule in some:
            alias = in_scope.get(rule.id)
            # Out of scope reads as passing.
            if (not alias or bool(getattr(obj, alias))) and _violates(
                rule, obj, tag_slugs, eol_cfg, coverage_days, vuln
            ):
                failing[rule.id].append(obj.pk)

    if light:
        # Name on the row → column of the query.
        names = {"pk": "pk"}
        for rule in light:
            if rule.check_type in _FIELD_CHECKS:
                names[rule.field] = _column(model, rule)
            elif rule.check_type == "required_cf":
                names["custom_fields"] = "custom_fields"
            if rule.id in in_scope:
                names[in_scope[rule.id]] = in_scope[rule.id]
        qs = base
        if coverage_days is not None:
            from api.support_coverage import annotate_devices

            # The coverage end rides the row: no query per device.
            qs = annotate_devices(qs)
            names["coverage_end_annotated"] = "coverage_end_annotated"
        platforms = {}
        if "eol_status" in checks:
            from api.models import Platform

            platforms = {
                p.pk: p for p in Platform.objects.filter(tenant=plan.tenant)
                .select_related("eol_mapping")
            }
            names["platform_id"] = "platform_id"
        if "software_target" in checks:
            from api.software_target import annotate

            # The target rides the row too.
            qs = annotate(qs)
            names["software_version"] = "software_version"
            names["_software_target"] = "_software_target"
        installs = (
            _installs(plan.tenant, object_type, plan.hosts)
            if any(r.check_type == "eol_status" and r.include_software for r in light) else {}
        )
        with statement_timeout(SCAN_TIMEOUT_MS):
            rows = qs.values_list(*names.values())
            for values in rows[:cap] if cap else rows.iterator(chunk_size=5000):
                obj = _Row(model._meta, names, values)
                if platforms:
                    obj.platform = platforms.get(obj.platform_id)
                if installs:
                    obj.installed_software = installs.get(obj.pk, _Row.installed_software)
                judge(obj, light, tags.get(obj.pk, frozenset()))
                if cap:
                    for rule in light:
                        judged.setdefault(rule.id, set()).add(obj.pk)
    if whole:
        limit = min(cap or OBJECT_CAP, OBJECT_CAP)
        relations = {f.name for f in model._meta.concrete_fields if f.is_relation}
        qs = base.select_related(*({r.field for r in whole} & relations))
        seen = set()
        for obj in qs[:limit]:
            judge(obj, whole, frozenset())
            seen.add(obj.pk)
        if len(seen) == limit and base.count() > limit:
            for rule in whole:
                judged[rule.id] = seen
    return failing, judged


def _tag_slugs(model, base, slugs: set[str]) -> dict:
    """``{pk: {slug}}`` for the rows of ``base`` that carry any of ``slugs``."""
    if not slugs:
        return {}
    from django.contrib.contenttypes.models import ContentType

    from core.models import TaggedItem

    out: dict = {}
    for pk, slug in TaggedItem.objects.filter(
        content_type=ContentType.objects.get_for_model(model), tag__slug__in=slugs,
        object_id__in=base.order_by().values("pk"),
    ).values_list("object_id", "tag__slug"):
        out.setdefault(pk, set()).add(slug)
    return out


def _installs(tenant, object_type: str, hosts=None) -> dict:
    """``{host pk: its installed software}`` with each install's mapping."""
    from api.models import InstalledSoftware

    host = "device_id" if object_type == "device" else "virtual_machine_id"
    out: dict = {}
    for sw in InstalledSoftware.objects.filter(
        tenant=tenant,
        **({f"{host}__isnull": False} if hosts is None else {f"{host}__in": hosts}),
    ).select_related("eol_mapping").order_by():
        out.setdefault(getattr(sw, host), _Installed()).append(sw)
    return out


#: Severities in the order the flat list takes them.
_WORST_FIRST = ("critical", "warning", "info")


def _judge(tenant, plan, rules, base_of, cap=None):
    """Judge ``rules``: ``(results, judged, unknown, errors)``. ``results`` is
    ``{rule id: {object type: [failing pk]}}``; a rule that cannot be judged
    is in ``errors`` and in no results. ``judged`` holds, for a rule and type
    that stopped short, the pks it did reach, and ``unknown`` the pks a
    connection check or a configuration rule could not decide.

    A connection check is read from its stored results; one that is not saved
    (a preview) is worked out here."""
    from django.db import DatabaseError

    from .installed import TooBroad

    models = _models()
    errors = {rule.id: plan.error(rule) for rule in rules}
    results: dict = {}
    judged: dict = {}
    unknown: dict = {}
    scans: dict[str, list] = {}
    live = []
    for rule in rules:
        if errors[rule.id] or plan.not_checked(rule):
            continue
        results[rule.id] = {}
        types = [t for t in rule.types if t in models]
        if rule.check_type in CONNECTION_CHECKS:
            if rule._state.adding:
                live.append(rule)
                continue
            for t in types:
                results[rule.id][t], unknown[rule.id, t] = _stored(rule, base_of(t))
            continue
        if rule.check_type not in ("expression", "config"):
            for t in types:
                scans.setdefault(t, []).append(rule)
            continue
        if rule.check_type == "config":
            from .config_rules import stored

            try:
                for t in types:
                    q = plan.scope_q(rule, t)
                    with statement_timeout():
                        rows = stored(rule, t, base_of(t) if q is None else base_of(t).filter(q))
                        results[rule.id][t], unknown[rule.id, t] = (
                            list(rows[state].values_list("pk", flat=True))
                            for state in ("failed", "unknown"))
            except (DatabaseError, TooBroad) as exc:
                errors[rule.id] = _query_error(exc)
                del results[rule.id]
                for t in types:
                    unknown.pop((rule.id, t), None)
            continue
        # Condition rules: SQL per (rule, type). A rule whose query fails on
        # any of its types reports the error and nothing else.
        try:
            for t in types:
                with statement_timeout():
                    failing, unsure = plan.split(rule, t, base_of(t))
                    results[rule.id][t] = list(failing.values_list("pk", flat=True))
                    if unsure is not None:
                        unknown[rule.id, t] = list(unsure.values_list("pk", flat=True))
        except (DatabaseError, TooBroad) as exc:
            errors[rule.id] = _query_error(exc)
            del results[rule.id]
            for t in types:
                unknown.pop((rule.id, t), None)
    if live:
        from .connections import compute
        from .models import CONNECTION_OBJECT_TYPE

        try:
            with statement_timeout(SCAN_TIMEOUT_MS):
                found = compute(tenant, plan, live, base_of)
        except DatabaseError as exc:
            found = {}
            errors.update({rule.id: _query_error(exc) for rule in live})
        for rule in live:
            t = CONNECTION_OBJECT_TYPE[rule.check_type]
            rows = found.get(rule.id, {})
            results[rule.id][t] = [pk for pk, (state, _f) in rows.items() if state == "failed"]
            unknown[rule.id, t] = [pk for pk, (state, _f) in rows.items() if state == "unknown"]
    # The other checks: one scan per object type, every rule of that type
    # applied to each row as it goes by - ten rules on addresses read the
    # addresses once (#200).
    for t, type_rules in scans.items():
        try:
            failing, stopped = _scan(plan, t, base_of(t), type_rules, cap)
        except (DatabaseError, TooBroad) as exc:
            for rule in type_rules:
                errors[rule.id] = _query_error(exc)
                results.pop(rule.id, None)
            continue
        for rule in type_rules:
            if rule.id in results:
                results[rule.id][t] = failing[rule.id]
                if rule.id in stopped:
                    judged[rule.id, t] = stopped[rule.id]
    return results, judged, unknown, errors


def _stored(rule, base) -> tuple[list, list]:
    """The failed and the unknown of a rule's stored results, of the rows in
    ``base``: an object deleted since is no longer counted."""
    from .models import ComplianceResult

    rows = ComplianceResult.objects.filter(rule=rule)
    return tuple(
        list(base.filter(pk__in=rows.filter(state=state).values("object_id"))
             .values_list("pk", flat=True))
        for state in ("failed", "unknown")
    )


def connection_details(tenant, pairs, scope=None) -> dict:
    """``{(rule id, object id): sentence}`` for the connection rules among
    ``(rule, object type, pk)`` pairs, named for the reader ``scope`` is for, and for the
    ones on configurations."""
    from .config_rules import seen
    from .connections import sentences
    from .models import ComplianceResult

    configs = {key: s.detail for key, s in seen(
        tenant, [p for p in pairs if p[0].check_type == "config"]).items()}
    configs = {(rid, str(pk)): text for (rid, pk), text in configs.items()}
    rules = {r.id: r for r, _t, _pk in pairs if r.check_type in CONNECTION_CHECKS}
    if not rules:
        return configs
    return configs | sentences(tenant, [
        (rules[rid], oid, state, facts) for rid, oid, state, facts in
        ComplianceResult.objects.filter(
            rule__in=rules, object_id__in={pk for r, _t, pk in pairs if r.id in rules},
        ).values_list("rule_id", "object_id", "state", "facts")
    ], scope)


def evaluate(tenant, rules=None, cap: int | None = None, scope=None, triage=None,
             universe=None, list_cap: int = LIST_CAP) -> dict:
    """Return per-rule violation counts + a flat violation list.

    ``scope(object_type, queryset)`` returns the rows of ``queryset`` the
    caller may view, or None for all of them: the flat list then names only
    those. The per-rule counts stay whole - a compliance grant says how many
    objects fail a rule, not which.

    ``universe(object_type, queryset)`` narrows the rows judged at all (the
    preview judges only what its caller may view); every row by default.

    ``triage`` is a :func:`triage_index`; read here when not given. Each
    violation carries its state, and each rule how many of its failures are
    open, acknowledged and snoozed.

    When the triage is read here, an acknowledged pair this run finds passing
    has its acknowledgement cleared (:func:`clear_passed_acknowledgements`):
    an acknowledgement follows one occurrence of a violation. Only the rules
    and rows this run judged count - a row it did not reach, or a rule with
    nothing to judge on (``not_checked``), is left as it is.

    The flat list holds ``list_cap`` violations, worst severity first: a
    warning rule that fails everywhere never keeps a critical one out.

    Every row is judged: a condition rule (``expression``) runs as SQL, one
    query per (rule, type), and the other checks share one scan per type of
    just the columns they read (:func:`_scan`). ``cap`` stops the scans
    early; ``judged`` on a rule's row says how many objects it got through
    when that is not all of them.
    """
    from django.utils import timezone

    if rules is None:
        rules = list(
            ComplianceRule.objects.filter(tenant=tenant, enabled=True)
        )
    acked: dict = {}
    if triage is None:
        rows = _triage_rows(tenant)
        triage = triage_index(tenant, rows=rows)
        acked = {(str(t.rule_id), str(t.object_id)): t for t in rows if t.acknowledged_at}
    models = _models()
    plan = Plan(tenant, rules)

    def base_of(object_type):
        qs = models[object_type].objects.filter(tenant=tenant)
        return universe(object_type, qs) if universe is not None else qs

    results, judged, unknown, errors = _judge(tenant, plan, rules, base_of, cap)

    # ── counts ──
    states = {rule.id: {ACKNOWLEDGED: 0, SNOOZED: 0} for rule in rules}
    failing_objects: dict[tuple[str, str], list] = {}
    for rule in rules:
        rid = str(rule.id)
        for t, ids in results.get(rule.id, {}).items():
            for pk in ids:
                oid = str(pk)
                tri = triage.get((rid, oid))
                state = tri["state"] if tri else OPEN
                if state != OPEN:
                    states[rule.id][state] += 1
                failing_objects.setdefault((t, oid), []).append(
                    (rule.name, rule.severity, state == OPEN))

    # ── the flat list: which pairs, then their rows in one read per type ──
    shown_cache: dict[str, set | None] = {}

    def shown_of(object_type):
        if object_type not in shown_cache:
            shown = None
            viewable = scope(object_type, base_of(object_type)) if scope is not None else None
            if viewable is not None:
                shown = set(viewable.order_by().values_list("pk", flat=True))
            shown_cache[object_type] = shown
        return shown_cache[object_type]

    pairs: list[tuple] = []
    for rule in sorted(rules, key=lambda r: _WORST_FIRST.index(r.severity)):
        for t, ids in results.get(rule.id, {}).items():
            room = list_cap - len(pairs)
            if room <= 0 or not ids:
                continue
            shown = shown_of(t)
            if shown is not None:
                ids = [pk for pk in ids if pk in shown]
            pairs += [(rule, t, pk) for pk in ids[:room]]
    objects: dict[str, dict] = {}
    for t in {t for _r, t, _pk in pairs}:
        qs = _listing_qs(models[t], t, [r for r, rt, _pk in pairs if rt == t])
        objects[t] = {
            o.pk: o for o in qs.filter(tenant=tenant, pk__in={
                pk for _r, rt, pk in pairs if rt == t})
        }

    connected = connection_details(tenant, pairs, scope) | found_details(
        tenant, pairs, getattr(scope, "may_view", None))
    tag_info: dict[str, dict] = {}
    violations = []
    for rule, object_type, pk in pairs:
        obj = objects[object_type].get(pk)
        if obj is None:
            continue  # gone since it was judged
        tags = tags_of(obj)
        for t in tags:
            tag_info.setdefault(
                t.slug, {"id": t.pk, "name": t.name, "color": t.color,
                         "text_color": t.text_color}
            )
        site_id, site_name = _site_of(object_type, obj)
        violations.append(
            {
                "rule_id": str(rule.id),
                "rule_name": rule.name,
                "severity": rule.severity,
                "object_type": object_type,
                "object_type_label": OBJECT_TYPES.get(object_type, object_type),
                "object_route": _ROUTES.get(object_type),
                "object_id": str(pk),
                "object_repr": str(obj)[:120],
                "detail": connected[rule.id, str(pk)] if (rule.id, str(pk)) in connected
                else "" if rule.check_type == "expression" else detail_for(
                    rule, obj, plan.eol if rule.check_type == "eol_status" else None,
                    plan.vuln if rule.check_type == "vulnerabilities" else None),
                "link": _link(rule, object_type, obj),
                "site_id": site_id,
                "site_name": site_name,
                "tags": sorted(t.slug for t in tags),
                **triage.get((str(rule.id), str(pk)), _OPEN_TRIAGE),
            }
        )

    # ── acknowledged pairs that pass now ──
    if acked:
        gone: dict[str, list] = {}
        by_id = {str(rule.id): rule for rule in rules}
        failed = {
            (str(rid), t): {str(pk) for pk in ids}
            for rid, by_type in results.items() for t, ids in by_type.items()
        }
        reached = {(str(rid), t): {str(pk) for pk in pks} for (rid, t), pks in judged.items()}
        # Unknown is not passing.
        undecided = {(str(rid), t): {str(pk) for pk in pks} for (rid, t), pks in unknown.items()}
        for (rid, oid), row in acked.items():
            key = (rid, row.object_type)
            if key in failed and oid not in failed[key] and oid not in undecided.get(key, ()) and (
                key not in reached or oid in reached[key]
            ):
                gone.setdefault(row.object_type, []).append((row, by_id[rid]))
        passed = []
        for t, items in gone.items():
            found = {o.pk: o for o in models[t].objects.filter(
                tenant=tenant, pk__in=[row.object_id for row, _rule in items])}
            passed += [(row, rule, found[row.object_id]) for row, rule in items
                       if row.object_id in found]
        clear_passed_acknowledgements(tenant, passed)

    rule_rows = []
    for rule in rules:
        types = [t for t in rule.types if t in models]
        if not types:
            continue
        by_type = {t: len(results.get(rule.id, {}).get(t, ())) for t in types}
        total = sum(by_type.values())
        n_acked = states[rule.id][ACKNOWLEDGED]
        n_snoozed = states[rule.id][SNOOZED]
        short = [len(judged[rule.id, t]) for t in types if (rule.id, t) in judged]
        rule_rows.append(
            {
                "id": str(rule.id),
                "name": rule.name,
                "object_type": types[0],
                "object_types": types,
                "object_type_label": type_label(types),
                "severity": rule.severity,
                "violations": total,
                "open": total - n_acked - n_snoozed,
                "acknowledged": n_acked,
                "snoozed": n_snoozed,
                "by_type": by_type,
                "error": errors[rule.id],
                "not_checked": None if errors[rule.id] else plan.not_checked(rule),
                "judged": min(short) if short else None,
                "asks_hosts": asks_hosts(rule),
                "check_type": rule.check_type,
                "unknown": sum(len(unknown.get((rule.id, t), ())) for t in types),
                "checked_at": (
                    rule.checked_at.isoformat()
                    if rule.check_type in CONNECTION_CHECKS and rule.checked_at else None),
            }
        )
    rule_rows.sort(key=lambda r: -r["violations"])
    return {
        "evaluated_at": timezone.now().isoformat(),
        "rules": rule_rows,
        "violations": violations,
        "total_violations": sum(r["violations"] for r in rule_rows),
        # Every object failing at least one rule, with (rule name, severity,
        # open) per failure. Counted whole like the per-rule counts. Not
        # serialised: callers pop it.
        "failing_objects": failing_objects,
        "tags": tag_info,
    }


def open_by_site(tenant, rules, scope, planned) -> tuple[dict, int]:
    """``({site id: [open failures, the same with planned objects]}, all
    failures)`` of ``rules`` over the rows ``scope`` lets the caller view -
    the Sites overview's count (``api.site_overview``). Nothing is written,
    acknowledgements included.

    Condition rules are counted in SQL, one grouped query per (rule, type).
    The other checks are judged in their shared scan, and the sites of what
    fails read once per type. ``planned`` maps an object type to the ``Q`` of
    its planned rows."""
    from django.db import DatabaseError
    from django.db.models import BooleanField, Count, ExpressionWrapper, Q, Value

    from .installed import TooBroad

    triage = triage_index(tenant)
    models = _models()
    out: dict[str, list[int]] = {}
    total = 0

    def add(site_id, installed, whole):
        got = out.setdefault(str(site_id), [0, 0])
        got[0] += installed
        got[1] += whole

    def site_path(object_type):
        if object_type == "site":
            return "pk"
        model = models[object_type]
        return "site_id" if any(f.name == "site" for f in model._meta.get_fields()) else None

    plan = Plan(tenant, rules)
    for rule in rules:
        if rule.check_type != "expression" or plan.error(rule):
            continue
        handled = [oid for (rid, oid), t in triage.items()
                   if rid == str(rule.id) and t["state"] != OPEN]
        got = []
        try:
            for object_type in rule.types:
                model = models.get(object_type)
                if model is None or site_path(object_type) is None:
                    continue
                path = site_path(object_type)
                failing, _unsure = plan.split(
                    rule, object_type, model.objects.filter(tenant=tenant))
                viewable = scope(object_type, failing)
                failing = failing if viewable is None else viewable
                open_q = ~Q(pk__in=handled) if handled else Q(pk__isnull=False)
                kept = open_q & ~planned[object_type] if object_type in planned else open_q
                with statement_timeout():
                    got += failing.order_by().values(path).annotate(
                        installed_=Count("pk", filter=kept),
                        open_=Count("pk", filter=open_q), all_=Count("pk"),
                    ).values_list(path, "installed_", "open_", "all_")
        except (DatabaseError, TooBroad):
            continue  # the Compliance page shows the rule's error
        for site_id, installed, whole, every in got:
            total += every
            if site_id is not None:
                add(site_id, installed, whole)

    checked = [r for r in rules if r.check_type != "expression"]
    if checked:
        def base_of(object_type):
            qs = models[object_type].objects.filter(tenant=tenant)
            viewable = scope(object_type, qs)
            return qs if viewable is None else viewable

        results, _judged, _unknown, _errors = _judge(tenant, plan, checked, base_of)
        by_type: dict[str, list] = {}
        for rid, found in results.items():
            for object_type, ids in found.items():
                total += len(ids)
                by_type.setdefault(object_type, []).extend((str(rid), pk) for pk in ids)
        for object_type, failures in by_type.items():
            path = site_path(object_type)
            if path is None or not failures:
                continue
            held = (ExpressionWrapper(planned[object_type], output_field=BooleanField())
                    if object_type in planned else Value(False, output_field=BooleanField()))
            where = {
                pk: (site_id, bool(is_planned))
                for pk, site_id, is_planned in models[object_type].objects.filter(
                    tenant=tenant, pk__in={pk for _rid, pk in failures}
                ).order_by().annotate(held_=held).values_list("pk", path, "held_")
            }
            for rid, pk in failures:
                site_id, is_planned = where.get(pk, (None, False))
                tri = triage.get((rid, str(pk)))
                if site_id is not None and (tri is None or tri["state"] == OPEN):
                    add(site_id, int(not is_planned), 1)
    return out, total


def preview_rule(tenant, rule, universe, sample: int = 25) -> dict:
    """An unsaved rule's counts per type: how many objects are in scope and
    how many fail, with up to ``sample`` failing objects each. Only the rows
    ``universe(object_type, queryset)`` keeps are judged, so the counts are
    the caller's own. Nothing is written, triage included."""
    from django.db import DatabaseError

    from .installed import TooBroad
    from .subjects import notes

    models = _models()
    plan = Plan(tenant, [rule])
    error = plan.error(rule)
    if error:
        return {"by_type": {}, "error": error, "not_checked": None}
    not_checked = plan.not_checked(rule)
    types = [t for t in rule.types if t in models]
    try:
        by_type = {
            t: {"in_scope": n, "failing": 0, "sample": []}
            for t, n in _in_scope(plan, rule, universe).items()
        }
    except (DatabaseError, TooBroad) as exc:
        return {"by_type": {}, "error": _query_error(exc), "not_checked": not_checked}
    if rule.check_type == "config":
        from .config_rules import having

        for t in types:
            inside = universe(t, models[t].objects.filter(tenant=tenant))
            scope_q = plan.scope_q(rule, t)
            inside = inside if scope_q is None else inside.filter(scope_q)
            there = having(tenant, t, inside)
            first = there.order_by("name", "pk").first()
            by_type[t] |= {"with_config": there.count(), "first": first and {
                "id": str(first.pk), "repr": str(first)[:120]}}
    if not_checked:
        return {"by_type": by_type, "error": None, "not_checked": not_checked}
    for t in types:
        def only(object_type, qs, t=t):
            return universe(object_type, qs) if object_type == t else qs.none()

        result = evaluate(tenant, rules=[rule], triage={}, universe=only, list_cap=sample)
        row = result["rules"][0] if result["rules"] else None
        if row and row["error"]:
            return {"by_type": by_type, "error": row["error"], "not_checked": None}
        by_type[t]["failing"] = row["violations"] if row else 0
        if rule.check_type in (*CONNECTION_CHECKS, "config") or asks_hosts(rule):
            by_type[t]["unknown"] = row["unknown"] if row else 0
        by_type[t]["sample"] = [
            {"id": v["object_id"], "repr": v["object_repr"], "site_name": v["site_name"]}
            | ({"detail": v["detail"]} if v["detail"] else {})
            for v in result["violations"] if v["object_type"] == t
        ]
        if asks_hosts(rule):
            base = universe(t, models[t].objects.filter(tenant=tenant))
            scope_q = plan.scope_q(rule, t)
            by_type[t]["notes"] = notes(
                tenant, t, plan.asts(rule), base.filter(scope_q) if scope_q is not None else base)
    return {"by_type": by_type, "error": None, "not_checked": None}


def _in_scope(plan, rule, universe) -> dict[str, int]:
    """How many objects ``rule`` judges, per type."""
    models = _models()
    out = {}
    for t in rule.types:
        if t not in models:
            continue
        base = universe(t, models[t].objects.filter(tenant=plan.tenant))
        scope_q = plan.scope_q(rule, t)
        with statement_timeout():
            out[t] = (base.filter(scope_q) if scope_q is not None else base).count()
    return out


def preview_rules(tenant, rules, universe) -> dict:
    """``{rule id: {in_scope, failing, not_checked, error}}`` for several
    unsaved rules at once (a pack's), over the rows ``universe`` keeps.
    Nothing is written."""
    from django.db import DatabaseError

    from .installed import TooBroad

    plan = Plan(tenant, rules)
    result = evaluate(tenant, rules=rules, triage={}, universe=universe, list_cap=0)
    rows = {r["id"]: r for r in result["rules"]}
    out = {}
    for rule in rules:
        row = rows.get(str(rule.id))
        error = row["error"] if row else "The rule has no object types."
        in_scope = 0
        if not error:
            try:
                in_scope = sum(_in_scope(plan, rule, universe).values())
            except (DatabaseError, TooBroad) as exc:
                error = _query_error(exc)
        out[rule.id] = {
            "in_scope": in_scope,
            "failing": row["violations"] if row else 0,
            "unknown": row["unknown"] if row else 0,
            "not_checked": row["not_checked"] if row else None,
            "error": error,
        }
    return out
