"""The ready-made rules as a page shows them, and adding the picked ones."""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from api.serializers import TagSerializer
from auth_api import rbac
from core.expressions import leaves
from core.models import Tag
from core.tags import find_visible_tag

from . import auto_tags, not_allowed
from .installed import SUBJECTS
from .models import ComplianceRule, Severity, TagRule
from .ready_made import BY_KEY, ENTRIES, GROUPS

MAX_AT_ONCE = len(ENTRIES)


def _hosts_with(entry, tenant, viewed, now) -> int:
    """Hosts of the reader that have it. The conditions of an entry are one part, or
    any of several."""
    n = 0
    for object_type, visible in viewed.items():
        ids: set = set()
        for _path, node in leaves(entry.condition()):
            subject = SUBJECTS[node["field"]]
            ids |= set(subject.rows(tenant, object_type, node["match"], now).filter(
                host__in=visible).order_by().values_list("host", flat=True).distinct())
        n += len(ids)
    return n


def _added(tenant) -> dict:
    out: dict = {}
    for model, name in ((TagRule, "tag"), (ComplianceRule, "not_allowed")):
        for key in model.objects.filter(tenant=tenant).exclude(ready_made="").values_list(
                "ready_made", flat=True):
            out.setdefault(key, set()).add(name)
    return out


def listing(request, tenant) -> dict:
    now, user = timezone.now(), request.user
    viewed = {t: rbac.restrict_queryset(
        auto_tags._model(t).objects.filter(tenant=tenant), user, tenant, t,
        "view").order_by().values("pk") for t in auto_tags.HOSTS}
    may_view = {slug: rbac.has_action(user, tenant, slug, "view")
                for slug in {s.slug for s in SUBJECTS.values()}}
    added = _added(tenant)
    tags = {tag: find_visible_tag(tag, tenant) for _k, _l, tag in GROUPS}
    entries = []
    for e in ENTRIES:
        field = "port" if e.port else "package"
        seen = may_view[SUBJECTS[field].slug]
        entries.append({
            "key": e.key, "group": e.group, "name": e.name,
            "looks_for": [f"Port {e.port}"] if e.port else [*e.windows, *e.linux],
            "publisher": e.publisher, "source": e.source, "sure": e.sure,
            "one_user": e.one_user, "tag": e.tag,
            # None: the reader may not see what is on a host.
            "hosts": _hosts_with(e, tenant, viewed, now) if seen else None,
            "added": sorted(added.get(e.key, ())),
        })
    return {
        "groups": [{"key": k, "label": label, "tag": tag} for k, label, tag in GROUPS],
        "tags": {name: TagSerializer(t).data for name, t in tags.items() if t},
        "entries": entries,
        "may": {"tag": rbac.has_action(user, tenant, "tag", "change"),
                "not_allowed": rbac.has_action(user, tenant, "compliancerule", "add")},
    }


def _items(data) -> list[tuple]:
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not 0 < len(items) <= MAX_AT_ONCE:
        raise ValidationError({"items": ["Tick at least one."]})
    out: dict = {}
    for item in items:
        entry = BY_KEY.get(str(item.get("key"))) if isinstance(item, dict) else None
        if entry is None:
            raise ValidationError({"items": ["There is no such entry."]})
        severity = item.get("not_allowed") or None
        if severity is not None and severity not in Severity.values:
            raise ValidationError({"items": ["Choose a severity."]})
        if item.get("tag") is True or severity:
            out[entry.key] = (entry, item.get("tag") is True, severity)
    if not out:
        raise ValidationError({"items": ["Tick at least one."]})
    return list(out.values())


def _tag(request, tenant, name: str):
    tag = find_visible_tag(name, tenant)
    if tag is None:
        if not rbac.has_action(request.user, tenant, "tag", "add"):
            raise PermissionDenied(f"There is no tag {name}, and you can't add tags.")
        tag = Tag.objects.create(tenant=tenant, name=name, slug=name)
    return tag


def _free_name(model, tenant, name: str) -> str:
    taken = {n.lower() for n in model.objects.filter(
        tenant=tenant, name__istartswith=name).values_list("name", flat=True)}
    return next(n for n in (name, *(f"{name} {i}" for i in range(2, len(taken) + 3)))
                if n.lower() not in taken)


def add(request, tenant, tag_rule_serializer) -> dict:
    """All of the picked ones or none, through the same checks as rules made by hand."""
    from .api import ComplianceRuleSerializer

    items, user = _items(request.data), request.user
    types = [t for t in auto_tags.HOSTS if rbac.has_action(user, tenant, t, "change")]
    done = _added(tenant)
    counts = {"added": 0, "compliance": 0}
    with transaction.atomic():
        for entry, tagged, severity in items:
            if tagged and "tag" not in done.get(entry.key, ()):
                body = {
                    "name": _free_name(TagRule, tenant, entry.name), "object_types": types,
                    "condition": entry.condition(),
                    "steps": [{"tag_ids": [_tag(request, tenant, entry.tag).pk]}]}
                if severity:
                    body["not_allowed_severity"] = severity
                rule = _saved(tag_rule_serializer(data=body), tenant, "tag", user)
                TagRule.objects.filter(pk=rule.pk).update(ready_made=entry.key)
                ComplianceRule.objects.filter(tag_rule=rule).update(ready_made=entry.key)
                counts["added"] += 1
                counts["compliance"] += bool(severity)
            elif severity and "not_allowed" not in done.get(entry.key, ()):
                scope, condition = not_allowed.parts(entry.condition())
                rule = _saved(ComplianceRuleSerializer(data={
                    "name": _free_name(ComplianceRule, tenant, f"{entry.name} not allowed"),
                    "object_types": list(auto_tags.HOSTS), "check_type": "expression",
                    "scope": scope, "condition": condition, "severity": severity,
                }, context={"request": request}), tenant, "compliancerule", user)
                ComplianceRule.objects.filter(pk=rule.pk).update(ready_made=entry.key)
                counts["compliance"] += 1
    return counts


def _saved(serializer, tenant, slug: str, user):
    verb = "change" if slug == "tag" else "add"
    if not rbac.has_action(user, tenant, slug, verb):
        raise PermissionDenied(
            f"You need {verb} on {'tags' if slug == 'tag' else 'compliance rules'}.")
    serializer.is_valid(raise_exception=True)
    return serializer.save(tenant=tenant)
