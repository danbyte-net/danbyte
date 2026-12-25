"""``/api/tag-rules/``: the rules that tag hosts, under *Governance → Rules* (#616).

Who may change tags may see and make them, with *change* on each kind of host a rule is
for: it does by itself what they may do by hand, no more (``compliance.auto_tags``)."""
from __future__ import annotations

from collections import defaultdict

from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from api.serializers import TagSerializer, TenantScopedPrimaryKeyRelatedField
from api.views import _get_active_tenant
from api.viewsets import TenantScopedViewSet
from auth_api import rbac
from auth_api.people_scope import current as people_now
from core.expressions import ExpressionError, is_unsure, leaves
from core.expressions import validate as validate_expression
from core.models import Tag

from . import auto_tags, not_allowed, version_match
from .api import _ref_errors, _regex_errors, _value_check, _view_scope, refs_for
from .fields import Registry
from .models import (
    AutomaticTag,
    ComplianceRule,
    Severity,
    TagRule,
    TagRuleException,
    TagRuleStep,
)
from .subjects import found, link, may_ask, not_on, not_seen, notes, why_not
from .tag_uses import refused, uses_of

MAX_STEPS = 10
#: Hosts named in a preview.
SAMPLE = 100
TYPE_LABELS = {"device": "devices", "virtualmachine": "virtual machines"}


class TagRuleStepSerializer(serializers.ModelSerializer):
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", many=True, queryset=Tag.objects.all(), write_only=True)
    version = serializers.JSONField(required=False, allow_null=True)

    class Meta:
        model = TagRuleStep
        fields = ["id", "version", "tags", "tag_ids"]

    def validate_version(self, value):
        if value is None:
            return None
        clean, problem = version_match.check(value)
        if problem:
            raise serializers.ValidationError(problem)
        return clean

    def validate_tag_ids(self, value):
        # A draft may have one that is not made yet (compliance.drafts).
        if not value and not self.context.get("tags_to_come"):
            raise serializers.ValidationError("Choose a tag.")
        return value


class TagRuleSerializer(serializers.ModelSerializer):
    steps = TagRuleStepSerializer(many=True)
    condition = serializers.JSONField()
    object_types = serializers.ListField(child=serializers.ChoiceField(
        choices=[(t, t) for t in auto_tags.HOSTS]), allow_empty=False)
    refs = serializers.SerializerMethodField()
    runs_as_name = serializers.SerializerMethodField()
    not_allowed = serializers.SerializerMethodField(
        help_text="The compliance rule made from it: ``{id, name, severity, enabled}``, or "
                  "null.")
    not_allowed_severity = serializers.ChoiceField(
        choices=Severity.choices, allow_null=True, required=False, write_only=True,
        help_text="Also not allowed: makes a compliance rule from the same conditions, "
                  "with this severity. null: none.")
    with_not_allowed = serializers.BooleanField(
        required=False, write_only=True,
        help_text="false: enabled switches this rule only, not the compliance rule beside it.")
    hosts = serializers.SerializerMethodField(
        help_text="How many hosts have a tag of this rule, of those you may view.")

    class Meta:
        model = TagRule
        fields = ["id", "name", "description", "enabled", "object_types", "condition", "refs",
                  "steps", "keep", "take_over", "runs_as_name", "hosts", "checked_at", "error",
                  "not_allowed", "not_allowed_severity", "with_not_allowed",
                  "created_at", "updated_at"]
        read_only_fields = ["checked_at", "error", "created_at", "updated_at"]

    # ── reading ──

    def _page(self) -> list[TagRule]:
        """The rules that are read at once."""
        parent = self.parent
        rows = list(parent.instance) if parent is not None and parent.instance is not None \
            else [self.instance] if self.instance is not None else []
        return [r for r in rows if isinstance(r, TagRule)]

    def _refs(self) -> dict:
        cache = self.context.get("tag_rule_refs")
        if cache is None:
            request = self.context["request"]
            cache = self.context["tag_rule_refs"] = refs_for(
                [as_compliance(r) for r in self._page()],
                _get_active_tenant(request), request.user)
        return cache

    def get_refs(self, obj) -> dict:
        if str(obj.pk) not in self._refs():
            request = self.context["request"]
            self._refs().update(refs_for(
                [as_compliance(obj)], _get_active_tenant(request), request.user))
        return self._refs().get(str(obj.pk), {})

    def get_runs_as_name(self, obj) -> str:
        return people_now().name(obj.runs_as) or ""

    def get_not_allowed(self, obj) -> dict | None:
        row = getattr(obj, "not_allowed", None)
        request = self.context["request"]
        if row is None or not rbac.has_action(
                request.user, obj.tenant, "compliancerule", "view"):
            return None
        return {"id": str(row.pk), "name": row.name, "severity": row.severity,
                "enabled": row.enabled}

    def get_hosts(self, obj) -> int:
        cache = self.context.get("tag_rule_hosts")
        if cache is None:
            cache = self.context["tag_rule_hosts"] = auto_tags.tagged_counts(
                self.context["request"], obj.tenant, self._page())
        if obj.pk not in cache:
            cache |= auto_tags.tagged_counts(self.context["request"], obj.tenant, [obj])
        return cache[obj.pk][0]

    # ── writing ──

    def validate_name(self, value):
        tenant = _get_active_tenant(self.context["request"])
        if TagRule.objects.filter(tenant=tenant, name=value).exclude(
                pk=getattr(self.instance, "pk", None)).exists():
            raise serializers.ValidationError("There is already a rule with this name.")
        return value

    def validate(self, attrs):
        request = self.context["request"]
        tenant, user = _get_active_tenant(request), request.user
        types = attrs.get("object_types") or list(self.instance.object_types)
        attrs["object_types"] = types = list(dict.fromkeys(types))
        for t in types:
            if not rbac.has_action(user, tenant, t, "change"):
                raise serializers.ValidationError({"object_types": [
                    f"You can't change {TYPE_LABELS[t]}, so a rule of yours can't tag them."]})
        condition = attrs.get("condition", getattr(self.instance, "condition", None))
        attrs["condition"] = condition = self._condition(
            condition, types, tenant, user, "condition" in attrs)
        self._steps(attrs, condition, tenant)
        self._not_allowed(attrs, condition, tenant, user)
        return attrs

    def _not_allowed(self, attrs, condition, tenant, user):
        """The compliance rule beside it: the rights for one, and conditions that can
        be turned round."""
        have = not_allowed.of(self.instance) if self.instance is not None else None
        severity = attrs.get("not_allowed_severity", have.severity if have else None)
        if have is None and severity is None:
            return
        if have and severity == have.severity and not rbac.has_action(
                user, tenant, "compliancerule", "change"):
            # Theirs to switch off, not to change for the other one too.
            if self._looks_for_more(attrs):
                raise serializers.ValidationError({"condition": [{"path": "", "detail": (
                    "A compliance rule looks for the same. To change what this rule looks for, "
                    "you need change on compliance rules.")}]})
            attrs["with_not_allowed"] = None
            attrs.pop("not_allowed_severity", None)
            return
        verb = "delete" if severity is None else "change" if have else "add"
        problem = None
        if not rbac.has_action(user, tenant, "compliancerule", verb):
            problem = f"You need {verb} on compliance rules."
        elif severity and not_allowed.parts(condition) is None:
            problem = not_allowed.NOT_POSSIBLE
        if problem:
            raise serializers.ValidationError({"not_allowed_severity": [problem]})
        attrs["not_allowed_severity"] = severity

    def _looks_for_more(self, attrs) -> bool:
        old = self.instance
        return attrs["condition"] != old.condition or set(attrs["object_types"]) != set(
            old.object_types) or ("steps" in attrs and [
                s.get("version") for s in attrs["steps"]] != [
                s.version for s in old.steps.all()])

    def _condition(self, ast, types, tenant, user, given):
        if not isinstance(ast, dict) or (ast.get("kind") == "group" and not ast.get("terms")):
            raise serializers.ValidationError(
                {"condition": [{"path": "", "detail": "Add a condition."}]})
        field_for = Registry(tenant).field_for(types)
        try:
            clean = validate_expression(ast, field_for, _value_check)
        except ExpressionError as exc:
            raise serializers.ValidationError({"condition": exc.errors}) from exc
        problems = (_ref_errors(clean, field_for, tenant, user) + _regex_errors(clean)
                    + not_seen(clean, lambda slug: rbac.has_action(user, tenant, slug, "view"), types)
                    + not_on(clean, types)
                    ) if given else []
        if problems:
            raise serializers.ValidationError({"condition": problems})
        return clean

    def _steps(self, attrs, condition, tenant):
        if "steps" in attrs:
            steps = [(s.get("version"), s["tags"]) for s in attrs["steps"]]
        else:
            steps = [(s.version, list(s.tags.all())) for s in self.instance.steps.all()]
        if not steps or len(steps) > MAX_STEPS:
            raise serializers.ValidationError(
                {"steps": [f"From 1 to {MAX_STEPS} rows of tags."]})
        versions = [v for v, _t in steps]
        if any(versions):
            leaf = auto_tags.version_leaf(condition)
            if leaf is None:
                raise serializers.ValidationError({"steps": [
                    "Tags by version need exactly one package or software that is installed"
                    " in the conditions."]})
            if leaf["match"].get("version"):
                raise serializers.ValidationError({"steps": [
                    "Take the version out of the condition: it is in the rows below."]})
            if not all(versions):
                raise serializers.ValidationError({"steps": ["Every row needs a version."]})
        elif len(steps) > 1:
            raise serializers.ValidationError({"steps": ["Every row needs a version."]})
        tags = {t.pk: t for _v, ts in steps for t in ts}
        rule = TagRule(pk=getattr(self.instance, "pk", None) or TagRule().pk,
                       tenant=tenant, condition=condition)
        doors = {pk: [u["label"] for u in uses_of(t) if u["door"]] for pk, t in tags.items()}
        problems = [refused(tags[pk], d) for pk, d in doors.items() if d]
        chain = auto_tags.chained(rule, tags)
        if chain:
            names = ", ".join(Tag.objects.filter(pk__in=chain).order_by("name").values_list(
                "name", flat=True))
            problems.append(f"{names}: one rule would set it and another asks for it. "
                            "Use what the first rule asks for instead.")
        if problems:
            raise serializers.ValidationError({"steps": problems})

    def _save(self, rule, steps):
        if steps is None:
            return
        before = steps_text(rule)
        rule.steps.all().delete()
        for n, step in enumerate(steps):
            row = TagRuleStep.objects.create(rule=rule, position=n, version=step.get("version"))
            row.tags.set(step["tags"])
        rule._prefetched_objects_cache = {}
        from audit.bulk import log_field_change

        log_field_change(rule, "sets", before, steps_text(rule))

    def create(self, validated_data):
        steps = validated_data.pop("steps")
        severity = validated_data.pop("not_allowed_severity", None)
        validated_data.pop("with_not_allowed", None)
        with transaction.atomic():
            rule = TagRule.objects.create(
                runs_as=self.context["request"].user, **validated_data)
            self._save(rule, steps)
            not_allowed.follow(rule, severity)
            if rule.enabled:
                auto_tags.request_rule(rule)
        return self._fresh(rule)

    def update(self, instance, validated_data):
        steps = validated_data.pop("steps", None)
        severity = validated_data.pop("not_allowed_severity", None)
        # None: the compliance rule beside it is not theirs to change.
        beside = validated_data.pop("with_not_allowed", True)
        switched = validated_data.get("enabled", instance.enabled) != instance.enabled
        with transaction.atomic():
            for k, v in validated_data.items():
                setattr(instance, k, v)
            instance.runs_as = self.context["request"].user
            instance.error = ""
            instance.save()
            self._save(instance, steps)
            if beside is not None:
                not_allowed.follow(instance, severity, switch=switched and beside)
            if instance.enabled:
                auto_tags.trim(instance)
                auto_tags.request_rule(instance)
            else:
                auto_tags.release(instance, keep=instance.keep)
        return self._fresh(instance)

    @staticmethod
    def _fresh(rule):
        return TagRule.objects.select_related("tenant", "runs_as", "not_allowed").get(pk=rule.pk)


def steps_text(rule) -> list[str]:
    """``["11 or older: OBSOLETE"]`` for the change log."""
    return [f"{version_match.words(s.version)}: " * bool(s.version)
            + ", ".join(sorted(t.name for t in s.tags.all())) for s in rule.steps.all()]


def as_compliance(rule: TagRule):
    """A tag rule as the engine of compliance rules reads one."""
    return ComplianceRule(pk=rule.pk, tenant=rule.tenant, name=rule.name,
                          check_type="expression", object_types=rule.object_types,
                          condition=rule.condition)


def _viewed(request, tenant, object_type: str):
    """The hosts the reader may view, or None for all."""
    return _view_scope(request, tenant)(
        object_type, auto_tags._model(object_type).objects.filter(tenant=tenant))


def _has_nodes(condition, version=None) -> list[dict]:
    return [n for _p, n in leaves(auto_tags.with_version(condition, version))
            if is_unsure(n)]


class TagRuleViewSet(TenantScopedViewSet):
    queryset = TagRule.objects.select_related("tenant", "runs_as", "not_allowed").prefetch_related(
        "steps__tags")
    serializer_class = TagRuleSerializer
    rbac_object_type = "tag"
    rbac_action_map = {"create": "change", "destroy": "change", "preview": "change",
                       "draft": "change",
                       "exceptions": "change", "ready_made": "view",
                       "ready_made_one": "view", "results": "view"}

    def get_queryset(self):
        # A rule has no site, its hosts do: changing one asks for the hosts (_covers), not
        # for its tags. One with a tag the reader may not view is not shown at all.
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        seen = rbac.restrict_queryset(
            Tag.objects.all(), self.request.user, tenant, "tag", "view")
        hidden = Tag.objects.filter(rule_steps__rule__tenant=tenant).exclude(
            pk__in=seen.order_by().values("pk"))
        return self.queryset.filter(tenant=tenant).exclude(
            pk__in=TagRuleStep.objects.filter(tags__in=hidden).values("rule"))

    def _assert_write_in_site_scope(self, response, action):
        """Not for a rule: it is at no site, and reaches no host its maker can't change."""

    def perform_create(self, serializer):
        serializer.save(tenant=self._tenant_or_403())

    def perform_update(self, serializer):
        self._covers(serializer.instance)
        serializer.save()

    @extend_schema(parameters=[OpenApiParameter(
        "with_not_allowed", OpenApiTypes.BOOL, description=(
            "true: the compliance rule made from it goes too. It stays otherwise."))])
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        self._covers(instance)
        beside = not_allowed.of(instance) if self.request.query_params.get(
            "with_not_allowed") in ("1", "true") else None
        if beside and not rbac.restrict_queryset(
                ComplianceRule.objects.filter(pk=beside.pk), self.request.user,
                instance.tenant, "compliancerule", "delete").exists():
            raise PermissionDenied("You can't delete the compliance rule made from it.")
        with transaction.atomic():
            if beside:
                beside.delete()
            instance.delete()

    def _covers(self, rule):
        """Who changes a rule changes the tags of all its hosts."""
        for object_type, column in auto_tags.HOSTS.items():
            rows = AutomaticTag.objects.filter(tag_rule=rule, **{f"{column}__isnull": False})
            mine = auto_tags.reach(rule.tenant, self.request.user, object_type)
            if rows.exclude(**{f"{column}__in": mine.order_by().values("pk")}).exists():
                raise PermissionDenied("This rule also tags hosts you can't change.")

    @extend_schema(
        summary="How many hosts each tag rule can't tell of", tags=["tags"],
        responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
            "not_checked: {rule id: hosts}, of the rules that are on and of the hosts you may "
            "view. A rule that can't be judged is left out.")))
    @action(detail=False, methods=["get"], url_path="results", pagination_class=None)
    def results(self, request):
        """Worked out when asked, apart from the list, which is quicker."""
        counts = auto_tags.not_checked(request, self._tenant_or_403(), list(self.get_queryset()))
        return Response({"not_checked": {str(pk): n for pk, n in counts.items()}})

    @extend_schema(
        summary="Try a tag rule before saving it", tags=["tags"],
        responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
            "tag, untag and not_checked as numbers of hosts, hosts: [{object_type, id, name, "
            "site_name, change, tags, found}], uses: {tag id: what the tag is used for}, "
            "notes: [what to know of the hosts], and error.")))
    @action(detail=False, methods=["post"], url_path="preview")
    def preview(self, request):
        """The rule in the body, judged on the hosts you may change. Nothing is saved.
        ``id`` names the rule that is being edited."""
        self._tenant_or_403()
        data = dict(request.data.items()) if hasattr(request.data, "items") else {}
        old = self.get_queryset().filter(pk=data.get("id")).first() if _uuid(data.get("id")) \
            else None
        data["name"] = data.get("name") or (old.name if old else "Preview")
        ser = self.get_serializer(old, data=data) if old else self.get_serializer(data=data)
        ser.is_valid(raise_exception=True)
        return Response(self._try(ser, old))

    @extend_schema(
        summary="Read a draft of a tag rule that has names in it, and try it", tags=["tags"],
        request=OpenApiTypes.OBJECT,
        responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
            "ok, body (the rule with ids), refs, problems: [{path, detail, options}], "
            "preview, new_tags: [{name, field, step}] that are not made yet, may_add_tags, "
            "used_tags: [{asked, tag}] and open: what the rule still needs.")))
    @action(detail=False, methods=["post"], url_path="draft")
    def draft(self, request):
        """``{rule, id?}``: as for a compliance rule (:mod:`compliance.drafts`)."""
        from .drafts import TAG, read

        return Response(read(self, TAG, request.data, self._try))

    def _try(self, ser, old) -> dict:
        tenant, v = self._tenant_or_403(), ser.validated_data
        rule = TagRule(pk=old.pk if old else TagRule().pk, tenant=tenant, name=v["name"],
                       object_types=v["object_types"], condition=v["condition"],
                       keep=v.get("keep", False), take_over=v.get("take_over", False))
        steps = [(s.get("version"), s["tags"]) for s in v["steps"]]
        return self._preview(rule, steps)

    def _preview(self, rule, steps) -> dict:
        tags = {t.pk: t for _v, ts in steps for t in ts}
        may_view = _view_scope(self.request, rule.tenant).may_view
        rows, unknown, error, said = [], 0, "", []
        total = {"tag": 0, "untag": 0}
        for object_type in rule.object_types:
            got = auto_tags.judge(rule, object_type, [(v, [t.pk for t in ts]) for v, ts in steps],
                                  user=self.request.user)
            if got.error:
                error = got.error
                continue
            unknown += len(got.unknown)
            if all(may_ask(n, may_view, [object_type]) for n in _has_nodes(rule.condition)):
                said += notes(rule.tenant, object_type, [rule.condition], auto_tags.reach(
                    rule.tenant, self.request.user, object_type))
            column = auto_tags.HOSTS[object_type]
            hosts = set(got.wanted) | got.without
            mine, by_hand = defaultdict(set), defaultdict(set)
            for h, t in AutomaticTag.objects.filter(
                    tag_rule=rule, **{f"{column}__in": hosts}).values_list(column, "tag"):
                mine[h].add(t)
            for h, t in auto_tags._items(object_type, tags, hosts).filter(
                    automatic__isnull=True).values_list("object_id", "tag"):
                by_hand[h].add(t)
            stays = auto_tags.exceptions(rule, object_type)
            change = {h: ("tag", w) for h, w in got.wanted.items()}
            for h in got.without:
                lost = set() if rule.keep and h not in stays else set(mine[h])
                if rule.take_over and h not in stays:
                    lost |= by_hand[h]
                if lost:
                    change[h] = ("untag", lost)
            for kind, _t in change.values():
                total[kind] += 1
            rows.append((object_type, change))
        return {**total, "not_checked": unknown, "error": error or None, "notes": said,
                "hosts": self._named(rule, steps, rows, tags, may_view),
                "uses": {str(pk): uses_of(t) for pk, t in tags.items()}}

    def _named(self, rule, steps, rows, tags, may_view) -> list[dict]:
        out = []
        for object_type, change in rows:
            shown = list(auto_tags._model(object_type).objects.filter(
                pk__in=change).select_related("site").order_by("name", "pk")[:SAMPLE])
            text = {}
            for version, ts in steps:
                nodes = [n for n in _has_nodes(rule.condition, version)
                         if may_ask(n, may_view, [object_type])]
                fits = [o.pk for o in shown if change[o.pk] == (
                    "tag", frozenset(t.pk for t in ts)) and o.pk not in text]
                if nodes and fits:
                    text |= found(rule.tenant, object_type, nodes, fits, hits=True)
            for o in shown:
                kind, ids = change[o.pk]
                out.append({
                    "object_type": object_type, "id": str(o.pk), "name": str(o),
                    "site_name": o.site.name if o.site else "", "change": kind,
                    "tags": [str(i) for i in tags if i in ids], "found": text.get(o.pk, "")})
        return sorted(out, key=lambda r: r["change"] == "tag")[:SAMPLE] \
            if any(r["change"] == "untag" for r in out) else out[:SAMPLE]

    @extend_schema(
        summary="The ready-made rules, and switching them on and off", tags=["tags"],
        request=OpenApiTypes.OBJECT,
        responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
            "uses: [{key, kind, name, about, tag, hosts, needs, waits, rule, may}]. POST "
            "{items: [{key, enabled, not_allowed, tag_id, options}]} answers {on, off}.")))
    @action(detail=False, methods=["get", "post"], url_path="ready-made")
    def ready_made(self, request):
        """Switching one on makes its rule, or switches the rule it has on again. Off
        never deletes a rule. ``not_allowed`` is a severity for the compliance rule
        beside it, ``tag_id`` and ``options`` count when the rule is made."""
        from . import ready_made_api

        tenant = self._tenant_or_403()
        if request.method == "GET":
            return Response(ready_made_api.listing(request, tenant))
        return Response(ready_made_api.switch(
            request, tenant, self.get_serializer, self._covers))

    @extend_schema(
        summary="One ready-made rule: its choices and the hosts it hits now", tags=["tags"],
        request=OpenApiTypes.OBJECT,
        responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
            "options, programs: [{key, label, looks_for, proposed, hosts}], condition, hosts: "
            "the first 5, total, not_checked. POST {options: {programs, versions, roles, names, "
            "days}, all} asks the same with other choices, or for all hosts, and saves "
            "nothing.")))
    @action(detail=False, methods=["get", "post"], url_path="ready-made/(?P<key>[a-z-]+)")
    def ready_made_one(self, request, key=None):
        from . import ready_made_api
        from .ready_made import BY_KEY

        tenant = self._tenant_or_403()
        if key not in BY_KEY:
            raise NotFound("There is no such ready-made rule.")
        data = request.data if isinstance(request.data, dict) else {}
        return Response(ready_made_api.one(
            request, tenant, BY_KEY[key], data.get("options"), data.get("all") is True))

    @extend_schema(
        summary="The hosts of a tag rule", tags=["tags"],
        responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
            "One page of a state: tagged, not_checked or exception. counts of all three.")))
    @action(detail=True, methods=["get"], url_path="hosts")
    def hosts(self, request, pk=None):
        rule = self.get_object()
        state = request.query_params.get("state") or "tagged"
        if state not in ("tagged", "not_checked", "exception"):
            raise serializers.ValidationError(
                {"state": ["One of tagged, not_checked, exception."]})
        search = (request.query_params.get("search") or "").strip()
        rows, counts = [], defaultdict(int)
        for object_type, column in auto_tags.HOSTS.items():
            if object_type not in rule.object_types:
                continue
            ids = {
                "tagged": set(AutomaticTag.objects.filter(
                    tag_rule=rule, **{f"{column}__isnull": False}).values_list(
                    column, flat=True)),
                "exception": auto_tags.exceptions(rule, object_type),
                "not_checked": auto_tags.judge(
                    rule, object_type, auto_tags.steps_of(rule), user=rule.runs_as).unknown
                if rule.enabled else set()}
            shown = auto_tags._model(object_type).objects.filter(tenant=rule.tenant)
            mine = _viewed(request, rule.tenant, object_type)
            if mine is not None:
                shown = shown.filter(pk__in=mine.order_by().values("pk"))
            if search:
                shown = shown.filter(name__icontains=search)
            for key, wanted in ids.items():
                hits = list(shown.filter(pk__in=wanted).order_by("name", "pk").values_list(
                    "pk", flat=True))
                counts[key] += len(hits)
                if key == state:
                    rows += [(object_type, h) for h in hits]
        page = self.paginate_queryset(rows)
        response = self.get_paginated_response(self._host_rows(rule, state, page))
        response.data["counts"] = {k: counts[k] for k in ("tagged", "not_checked", "exception")}
        return response

    def _host_rows(self, rule, state, page) -> list[dict]:
        may_view = _view_scope(self.request, rule.tenant).may_view
        nodes = [n for n in _has_nodes(rule.condition)
                 if may_ask(n, may_view, rule.object_types)]
        by_type = defaultdict(list)
        for object_type, pk in page:
            by_type[object_type].append(pk)
        objects, text, tags = {}, {}, defaultdict(list)
        for object_type, ids in by_type.items():
            column = auto_tags.HOSTS[object_type]
            objects |= {o.pk: o for o in auto_tags._model(object_type).objects.filter(
                pk__in=ids).select_related("site")}
            if nodes and state == "tagged":
                text |= found(rule.tenant, object_type, nodes, ids, hits=True)
            elif nodes and state == "not_checked":
                for version, _t in auto_tags.steps_of(rule):
                    text |= why_not(rule.tenant, object_type, [
                        n for n in _has_nodes(rule.condition, version)
                        if may_ask(n, may_view, [object_type])], ids)
            for a in AutomaticTag.objects.filter(
                    tag_rule=rule, **{f"{column}__in": ids}).select_related("tag", "tag_rule"):
                # Drawn as on the host itself.
                a.tag.automatic = auto_tags.note([a])
                tags[getattr(a, column)].append(a)
        return [{
            "object_type": t, "object_id": str(pk), "object_repr": str(objects[pk]),
            "site_name": objects[pk].site.name if objects[pk].site else "",
            "detail": text.get(pk, ""), "link": link(t, pk, nodes) if nodes else "",
            "tags": TagSerializer([a.tag for a in tags[pk]], many=True).data,
            "since": min(a.added_at for a in tags[pk]).isoformat() if tags[pk] else None,
        } for t, pk in page if pk in objects]

    @extend_schema(
        summary="Leave a host out of a tag rule, or take it in again", tags=["tags"],
        request=OpenApiTypes.OBJECT, responses={204: None})
    @action(detail=True, methods=["post", "delete"], url_path="exceptions")
    def exceptions(self, request, pk=None):
        """``{object_type, object_id}``. The rule's tag goes from the host at once."""
        rule = self.get_object()
        data = request.data if request.method == "POST" else {
            **request.query_params.dict(),
            **(request.data if isinstance(request.data, dict) else {})}
        object_type, host_id = str(data.get("object_type")), data.get("object_id")
        if object_type not in auto_tags.HOSTS or not _uuid(host_id):
            raise serializers.ValidationError({"object_id": ["Choose a device or VM."]})
        host = auto_tags.reach(rule.tenant, request.user, object_type).filter(pk=host_id).first()
        if host is None:
            raise serializers.ValidationError({"object_id": ["Choose a host you can change."]})
        where = {"rule": rule, auto_tags.HOSTS[object_type]: host.pk}
        if request.method == "POST":
            TagRuleException.objects.get_or_create(
                **where, defaults={"created_by": request.user})
        else:
            TagRuleException.objects.filter(**where).delete()
        if rule.enabled:
            auto_tags.run(rule.tenant_id, {object_type: {host.pk}}, rules=[rule])
        from audit.bulk import log_field_change

        out = request.method == "POST"
        log_field_change(rule, "exception", None if out else str(host), str(host) if out else None)
        return Response(status=204)


def _uuid(value) -> bool:
    from uuid import UUID

    try:
        UUID(str(value))
    except ValueError:
        return False
    return True
