"""What a tag decides, and the one rule about it (#616):

**a tag that opens access is never set by a rule, and a tag a rule sets never opens
access.** Who may install a program on a host could otherwise choose which login
Danbyte uses there, who may see it, or who has to approve a change.

:data:`USES` lists every use of a tag that decides something. A :class:`Use` with
``door=True`` opens access. Both directions are checked here: :func:`check_rule_tags`
when a rule gets a tag (and again at every run), and the signals of :func:`connect` when
anything behind a door does - whichever way the write comes in.

A new use of tags for access belongs in this list. ``compliance.tests_tag_uses`` fails
when a model or a module starts to read tags and is not known there.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from django.core.exceptions import FieldError, ValidationError
from django.db import transaction
from django.db.models import Q


@dataclass(frozen=True)
class Use:
    key: str
    #: One of them and several of them, as they read in a sentence.
    one: str
    many: str
    #: It decides which login a host gets, who may do something or who approves it.
    door: bool
    #: How many of them use the tag.
    count: Callable
    #: The model fields that hold the tag, for the test.
    covers: tuple[str, ...]


# ─── finders ─────────────────────────────────────────────────────────────────


def _in_tenant(qs, tag):
    """A global tag is seen by every tenant."""
    return qs if tag.tenant_id is None else qs.filter(tenant=tag.tenant_id)


def _asks_for(path: str, value, tag) -> bool:
    from core.models import Tag

    parts = path.split("__")
    at = next((i for i, p in enumerate(parts) if p in ("tags", "tagged_items")), None)
    if at is None:
        return False
    rest = parts[at + 1:]
    if parts[at] == "tagged_items" and rest[:1] == ["tag"]:
        rest = rest[1:]
    if rest[:1] == ["isnull"]:
        return True  # any tag makes the difference
    fields = {f.name for f in Tag._meta.get_fields()} | {"pk", "tenant_id"}
    if not rest or rest[0] not in fields:
        rest = ["pk", *rest]
    try:
        return Tag.objects.filter(pk=tag.pk).filter(**{"__".join(rest): value}).exists()
    except (FieldError, ValueError, TypeError, ValidationError):
        return True


def constraint_names(constraints, tag) -> bool:
    """Whether a permission's row constraints ask for ``tag``, on any path that leads
    through tags. What can't be read counts as asking for it."""
    if isinstance(constraints, dict):
        constraints = [constraints]
    if not isinstance(constraints, list):
        return False
    return any(_asks_for(str(path), value, tag) for terms in constraints
               if isinstance(terms, dict) for path, value in terms.items())


def _permissions(tag) -> int:
    from auth_api.models import ObjectPermission

    qs = ObjectPermission.objects.all()
    if tag.tenant_id is not None:
        qs = qs.filter(Q(tenants__isnull=True) | Q(tenants=tag.tenant_id)).distinct()
    return sum(constraint_names(p.constraints, tag) for p in qs)


def _approvals(tag) -> int:
    from planning.models import ApprovalRule

    return _in_tenant(ApprovalRule.objects.filter(
        when=ApprovalRule.When.TAGS, match__contains=[str(tag.pk)]), tag).count()


def sends_login(policy) -> bool:
    """Whether a monitoring policy's checks sign in or carry a community."""
    from monitoring.models import CheckTemplate

    if policy._state.adding:
        return False
    return any(t.secret_params for t in CheckTemplate.objects.filter(
        Q(monitoring_policies=policy) | Q(monitoring_profiles__policies=policy)).distinct())


def _policies(tag):
    from monitoring.models import MonitoringPolicy

    return _in_tenant(MonitoringPolicy.objects.filter(match_tags__contains=[tag.slug]), tag)


def _slugs(app_model: str, field: str) -> Callable:
    def count(tag) -> int:
        from django.apps import apps

        return _in_tenant(apps.get_model(app_model).objects.filter(
            **{f"{field}__contains": [tag.slug]}), tag).count()
    return count


def _m2m(app_model: str, field: str) -> Callable:
    def count(tag) -> int:
        from django.apps import apps

        return apps.get_model(app_model).objects.filter(**{field: tag}).count()
    return count


def tag_ids_in(ast) -> set[str]:
    """The tags an expression asks for."""
    from core.expressions import leaves

    return {str(v) for _path, node in leaves(ast)
            if node.get("field") == "tags" and node.get("cmp") in ("in", "not_in")
            for v in node.get("values") or ()}


def _conditions(tag) -> int:
    from .models import ComplianceRule

    return sum(
        r.tag == tag.slug or str(tag.pk) in tag_ids_in(r.scope) | tag_ids_in(r.condition)
        for r in _in_tenant(ComplianceRule.objects.all(), tag))


USES: tuple[Use, ...] = (
    Use("shared_login", "a shared login", "shared logins", True,
        _m2m("monitoring.SharedCredential", "tags"), ("monitoring.SharedCredential.tags",)),
    # Not said whose: they are private.
    Use("personal_login", "a personal login", "personal logins", True,
        _m2m("monitoring.PersonalLogin", "default_tags"),
        ("monitoring.PersonalLogin.default_tags",)),
    Use("permission", "a permission", "permissions", True, _permissions,
        ("auth_api.ObjectPermission.constraints",)),
    Use("approval", "an approval rule", "approval rules", True, _approvals,
        ("planning.ApprovalRule.match",)),
    Use("policy_login", "a monitoring policy with a login", "monitoring policies with a login",
        True, lambda tag: sum(sends_login(p) for p in _policies(tag)),
        ("monitoring.MonitoringPolicy.match_tags",)),
    # The PRTG group it puts a host in hands its credentials down.
    Use("prtg_policy", "a PRTG policy", "PRTG policies", True,
        _slugs("prtg.PrtgPolicy", "match_tags"), ("prtg.PrtgPolicy.match_tags",)),
    Use("policy", "a monitoring policy", "monitoring policies", False,
        lambda tag: sum(not sends_login(p) for p in _policies(tag)),
        ("monitoring.MonitoringPolicy.match_tags",)),
    Use("alert_rule", "an alert rule", "alert rules", False,
        _slugs("monitoring.AlertRule", "match_tag_slugs"),
        ("monitoring.AlertRule.match_tag_slugs",)),
    Use("silence", "a silence", "silences", False,
        _slugs("monitoring.Silence", "match_tag_slugs"),
        ("monitoring.Silence.match_tag_slugs",)),
    Use("sla", "an SLA", "SLAs", False, _slugs("monitoring.SlaCheckGroup", "match_tags"),
        ("monitoring.SlaCheckGroup.match_tags",)),
    Use("channel", "a notification channel", "notification channels", False,
        _m2m("monitoring.NotificationChannel", "match_tags"),
        ("monitoring.NotificationChannel.match_tags",)),
    Use("problem_rule", "a rule for reported problems", "rules for reported problems", False,
        _m2m("problems.ProblemRule", "tags"), ("problems.ProblemRule.tags",)),
    Use("config_context", "a config context", "config contexts", False,
        _m2m("api.ConfigContext", "tags"), ("api.ConfigContext.tags",)),
    Use("profile", "a device profile", "device profiles", False,
        _m2m("profiles.DeviceProfile", "add_tags"), ("profiles.DeviceProfile.add_tags",)),
    Use("compliance", "a compliance rule", "compliance rules", False, _conditions,
        ("compliance.ComplianceRule.tag",)),
)


def uses_of(tag) -> list[dict]:
    """``[{key, label, count, door}]`` of what ``tag`` decides now."""
    return [{"key": u.key, "label": u.one if n == 1 else f"{n} {u.many}", "count": n,
             "door": u.door} for u in USES if (n := u.count(tag))]


def doors_of(tag) -> list[str]:
    """What ``tag`` opens: ``["a shared login", "2 permissions"]``."""
    return [u["label"] for u in uses_of(tag) if u["door"]]


# ─── the tags rules set ──────────────────────────────────────────────────────


def automatic_ids(ids=None) -> set[int]:
    """The tags a rule sets, on or off, or that a rule has put somewhere."""
    from .models import AutomaticTag, ComplianceRule, TagRuleStep

    out: set = set()
    for rows in (TagRuleStep.tags.through.objects, ComplianceRule.fail_tags.through.objects,
                 ComplianceRule.pass_tags.through.objects, AutomaticTag.objects):
        qs = rows.all() if ids is None else rows.filter(tag__in=list(ids))
        out |= set(qs.order_by().values_list("tag", flat=True).distinct())
    return out


def _join(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def refused(tag, doors) -> str:
    one = len(doors) == 1 and not doors[0][0].isdecimal()
    return (f"{tag.name} can't be set by a rule: {_join(doors)} {'uses' if one else 'use'}"
            " it to give access. Choose another tag.")


def check_rule_tags(tags, field: str = "tags") -> None:
    """A rule is about to set ``tags``."""
    problems = [refused(t, doors) for t in tags if (doors := doors_of(t))]
    if problems:
        raise ValidationError({field: problems})


def _refuse_door(field: str, tags) -> None:
    raise ValidationError({field: [
        f"{_join(sorted(t.name for t in tags))} {'is' if len(tags) == 1 else 'are'} set by a"
        " rule. A tag that gives access has to be set by hand. Choose another tag."]})


def _check_door(field: str, tag_ids) -> None:
    from core.models import Tag

    hit = automatic_ids(tag_ids)
    if hit:
        _refuse_door(field, list(Tag.objects.filter(pk__in=hit)))


# ─── the other way round: signals ────────────────────────────────────────────


def _login_tags(field: str):
    def check(sender, instance, action, reverse, pk_set, **kwargs):
        # After the write, inside its transaction: refusing undoes it.
        if action == "post_add" and pk_set:
            _check_door(field, [instance.pk] if reverse else pk_set)
    return check


def _permission(sender, instance, raw=False, **kwargs):
    from core.models import Tag

    if raw or "tag" not in str(instance.constraints or ""):
        return
    tags = Tag.objects.filter(pk__in=automatic_ids())
    if not instance._state.adding:
        tenants = list(instance.tenants.values_list("pk", flat=True))
        if tenants:
            tags = tags.filter(Q(tenant__in=tenants) | Q(tenant__isnull=True))
    hit = [t for t in tags if constraint_names(instance.constraints, t)]
    if hit:
        _refuse_door("constraints", hit)


def _permission_tenants(sender, instance, action, reverse, pk_set, model, **kwargs):
    if action == "post_add" and pk_set:
        for perm in model.objects.filter(pk__in=pk_set) if reverse else [instance]:
            _permission(None, perm)


def _approval(sender, instance, raw=False, **kwargs):
    if not raw and instance.when == "tags":
        _check_door("match", [int(v) for v in instance.match if str(v).isdecimal()])


def _by_slug(instance) -> None:
    from core.models import Tag

    tags = Tag.objects.filter(slug__in=[str(s) for s in instance.match_tags or ()]).filter(
        Q(tenant=instance.tenant_id) | Q(tenant__isnull=True))
    _check_door("match_tags", list(tags.values_list("pk", flat=True)))


def _prtg_policy(sender, instance, raw=False, **kwargs):
    if not raw and instance.match_tags:
        _by_slug(instance)


def _monitoring_policy(sender, instance, raw=False, **kwargs):
    if not raw and instance.match_tags and sends_login(instance):
        _by_slug(instance)


def _policy_checks(sender, instance, action, reverse, pk_set, model, **kwargs):
    """Checks added to a policy, or to a profile of one."""
    if action != "post_add" or not pk_set:
        return
    for row in model.objects.filter(pk__in=pk_set) if reverse else [instance]:
        for policy in row.policies.all() if hasattr(row, "policies") else [row]:
            _monitoring_policy(None, policy)


def _check_template(sender, instance, raw=False, **kwargs):
    """A check that starts to sign in."""
    from monitoring.models import MonitoringPolicy

    if raw or instance._state.adding or not instance.secret_params:
        return
    for policy in MonitoringPolicy.objects.exclude(match_tags=[]).filter(
            Q(templates=instance) | Q(profiles__templates=instance)).distinct():
        _by_slug(policy)


class _Undo(Exception):
    pass


def _renamed(sender, instance, raw=False, **kwargs):
    """A tag a rule sets gets the name or slug something asks for."""
    if raw or instance._state.adding or not automatic_ids([instance.pk]):
        return
    before = sender.objects.filter(pk=instance.pk).first()
    now = {"name": instance.name, "slug": instance.slug, "tenant_id": instance.tenant_id,
           "owning_site_id": instance.owning_site_id, "color": instance.color}
    if before is None or all(getattr(before, k) == v for k, v in now.items()):
        return
    doors: list = []
    try:
        # Asked of the database as it would be, and taken back.
        with transaction.atomic():
            sender.objects.filter(pk=instance.pk).update(**now)
            doors = doors_of(instance)
            raise _Undo
    except _Undo:
        pass
    if doors:
        raise ValidationError({"name": [refused(instance, doors)]})


def check_merge(source, target) -> None:
    """The tag that is left would be set by a rule and open something."""
    if automatic_ids([source.pk, target.pk]):
        doors = doors_of(source) or doors_of(target)
        if doors:
            raise ValidationError({"into": [refused(target, doors)]})


def _rule_tags(sender, instance, action, reverse, pk_set, **kwargs):
    from core.models import Tag

    if action == "post_add" and pk_set:
        check_rule_tags([instance] if reverse else Tag.objects.filter(pk__in=pk_set))


def connect() -> None:
    from django.db.models.signals import m2m_changed, pre_save

    from auth_api.models import ObjectPermission
    from core.models import Tag
    from monitoring.models import (
        CheckTemplate,
        MonitoringPolicy,
        MonitoringProfile,
        PersonalLogin,
        SharedCredential,
    )
    from planning.models import ApprovalRule
    from prtg.models import PrtgPolicy

    from .models import ComplianceRule, TagRuleStep

    for sender, handler in (
            (ObjectPermission, _permission), (ApprovalRule, _approval),
            (PrtgPolicy, _prtg_policy), (MonitoringPolicy, _monitoring_policy),
            (CheckTemplate, _check_template), (Tag, _renamed)):
        pre_save.connect(handler, sender=sender, dispatch_uid=f"tag-uses-{sender.__name__}")
    for sender, handler in (
            (SharedCredential.tags.through, _login_tags("tag_ids")),
            (PersonalLogin.default_tags.through, _login_tags("default_tag_ids")),
            (ObjectPermission.tenants.through, _permission_tenants),
            (MonitoringPolicy.templates.through, _policy_checks),
            (MonitoringPolicy.profiles.through, _policy_checks),
            (MonitoringProfile.templates.through, _policy_checks),
            (TagRuleStep.tags.through, _rule_tags),
            (ComplianceRule.fail_tags.through, _rule_tags),
            (ComplianceRule.pass_tags.through, _rule_tags)):
        m2m_changed.connect(handler, sender=sender, weak=False,
                            dispatch_uid=f"tag-uses-{sender.__name__}")
