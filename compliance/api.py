"""Compliance rule CRUD + on-demand evaluation for the SPA."""
from __future__ import annotations

from types import SimpleNamespace

from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
)
from rest_framework import serializers
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.serializers import TagSerializer, TenantScopedPrimaryKeyRelatedField
from api.views import _get_active_tenant
from api.viewsets import TenantScopedViewSet
from auth_api import rbac
from core.expressions import ExpressionError, leaves, regex_error
from core.expressions import validate as validate_expression
from core.models import Tag
from danbyte_checks import patterns

from . import config_match, config_rules
from .connections import sentences
from .engine import (
    _link,
    asks_hosts,
    config_not_known_for,
    connection_details,
    connection_results_for,
    detail_for,
    evaluate,
    evaluate_for_object,
    not_checked_for,
    not_read_for,
    preview_rule,
    type_label,
    valid_pk,
    why_not_read,
)
from .fields import REF_MODELS, ref_model, refs_of
from .models import (
    CONFIG_FIELDS,
    CONFIG_OBJECT_TYPES,
    CONNECTION_CHECKS,
    CONNECTION_OBJECT_TYPE,
    COVERAGE_OBJECT_TYPES,
    EOL_OBJECT_TYPES,
    OBJECT_TYPES,
    SOFTWARE_TARGET_OBJECT_TYPES,
    VULN_OBJECT_TYPES,
    ComplianceRule,
)
from .packs import rule_pack
from .runs import request_run, state_of
from .subjects import SUBJECTS, not_on, not_seen, offered, there


def _type_registry():
    """object_type slug → (model, serializer class). Imported lazily to avoid a
    circular import at module load (api.serializers imports from api.viewsets)."""
    from api import models as m
    from api import serializers as s

    return {
        "prefix": (m.Prefix, s.PrefixSerializer),
        "ipaddress": (m.IPAddress, s.IPAddressSerializer),
        "device": (m.Device, s.DeviceSerializer),
        "vlan": (m.VLAN, s.VLANSerializer),
        "vrf": (m.VRF, s.VRFSerializer),
        "site": (m.Site, s.SiteSerializer),
        "virtualmachine": (m.VirtualMachine, s.VirtualMachineSerializer),
    }


def _list_queryset(model):
    """The type's own list queryset - its joins and per-page annotations - so
    a page of violating rows costs what a page of that list costs."""
    from api.api_urls import router

    for _prefix, viewset, _basename in router.registry:
        qs = getattr(viewset, "queryset", None)
        if qs is not None and qs.model is model:
            return qs.all()
    return model.objects.all()


def _serialize_violating_objects(rule, violations, request) -> dict[str, list]:
    """The failing rows for one rule, per object type, each serialized with
    its type's real serializer as its list serializes them, in violation
    order.

    A compliance grant says which rules fail, not what the failing objects
    hold: the rows are cut to what the caller may view of each type, and a
    caller who cannot view a type gets none of it."""
    registry = _type_registry()
    ids_by_type: dict[str, list[str]] = {}
    for v in violations:
        ids_by_type.setdefault(v["object_type"], []).append(v["object_id"])
    out: dict[str, list] = {}
    for object_type in rule.types:
        entry = registry.get(object_type)
        ids = ids_by_type.get(object_type) or []
        if entry is None or not ids:
            out[object_type] = []
            continue
        model, serializer_cls = entry
        slug = model._meta.model_name
        if not rbac.has_action(request.user, rule.tenant, slug, "view"):
            out[object_type] = []
            continue
        qs = rbac.restrict_queryset(
            _list_queryset(model).filter(tenant=rule.tenant, pk__in=ids),
            request.user, rule.tenant, slug, "view",
        )
        by_id = {str(obj.pk): obj for obj in qs}
        ordered = [by_id[i] for i in ids if i in by_id]
        # A list context, so the detail-only tab counts are skipped exactly as
        # on the type's own list page.
        view = SimpleNamespace(action="list", request=request)
        out[object_type] = serializer_cls(
            ordered, many=True, context={"request": request, "view": view}
        ).data
    return out


# ─── Scope and conditions ────────────────────────────────────────────────────


def _ast_refs(ast, field_for) -> list[tuple[str, str, str]]:
    """``(path, ref model key, id)`` for every reference value in ``ast``."""
    out = []
    for path, node in leaves(ast):
        field = field_for(node.get("field"))
        if field is not None:
            out += [(f"{path}.{sub}" if path else sub, ref, v)
                    for ref, v, sub in refs_of(node, field)]
    return out


def _tenant_rows(ref: str, tenant, ids):
    from django.db.models import Q

    model = ref_model(ref)
    qs = model.objects.filter(pk__in=list(ids))
    if REF_MODELS[ref].shared_null_tenant:
        return qs.filter(Q(tenant=tenant) | Q(tenant__isnull=True))
    return qs.filter(tenant=tenant)


def _ref_errors(ast, field_for, tenant, user) -> list[dict]:
    """Every reference in ``ast`` must be the tenant's - and, for a catalog
    bound to sites, one the writer may view. One query per catalog."""
    from auth_api.site_paths import site_path_for

    by_ref: dict[str, list[tuple[str, str]]] = {}
    for path, ref, value in _ast_refs(ast, field_for):
        by_ref.setdefault(ref, []).append((path, value))
    errors = []
    for ref, items in by_ref.items():
        qs = _tenant_rows(ref, tenant, {
            v for _p, v in items if valid_pk(ref_model(ref), v)})
        slug = qs.model._meta.model_name
        if user is not None and site_path_for(slug, tenant) is not None:
            qs = rbac.restrict_queryset(qs, user, tenant, slug, "view")
        found = {str(pk) for pk in qs.values_list("pk", flat=True)}
        noun = REF_MODELS[ref].noun
        for path, value in items:
            if value not in found:
                errors.append({"path": path, "detail": f"Not one of this tenant's {noun}s."})
    return errors


def _regex_errors(ast) -> list[dict]:
    errors = []
    for path, node in leaves(ast):
        if node.get("cmp") in ("matches", "not_matches"):
            problem = regex_error(node.get("value") or "")
            if problem:
                errors.append({"path": f"{path}.value" if path else "value",
                               "detail": problem})
    return errors


def _value_check(field, value) -> str | None:
    if field.ref and not valid_pk(ref_model(field.ref), value):
        return "Not a valid id."
    return None


def _is_blank_ast(ast) -> bool:
    return ast in (None, {}, []) or (
        isinstance(ast, dict) and ast.get("kind") == "group" and not ast.get("terms")
    )


def ref_rows(ref: str, ids, tenant, user) -> dict[str, dict]:
    """``{id: {model, name, color, missing[, hidden]}}`` for the rows of one
    catalog that still exist."""
    rows: dict[str, dict] = {}
    ids = {i for i in ids if valid_pk(ref_model(ref), i)}
    qs = _tenant_rows(ref, tenant, ids)
    slug = qs.model._meta.model_name
    decision = rbac.row_filter(user, tenant, slug, "view") if user is not None else True
    if decision is None:
        visible = set()
    elif decision is True:
        visible = None
    else:
        try:
            visible = {str(pk) for pk in qs.filter(decision).values_list("pk", flat=True)}
        except Exception:  # noqa: BLE001 - a constraint that doesn't fit: show nothing
            visible = set()
    for obj in qs:
        key = str(obj.pk)
        if visible is not None and key not in visible:
            rows[key] = {"model": ref, "name": None, "color": "", "missing": False,
                         "hidden": True}
        else:
            rows[key] = {"model": ref, "name": str(obj),
                         "color": getattr(obj, "color", "") or "", "missing": False}
    return rows


def refs_for(rules, tenant, user) -> dict:
    """``{rule id: {ref id: {model, name, color, missing[, hidden]}}}`` for the
    references in each rule's scope and conditions, so a page draws their
    badges without a lookup per value. One query per catalog for the rows,
    and one more where the reader may view only some of them. A row the
    reader may not view reads as ``{"name": None, "hidden": True}``."""
    from .fields import Registry

    registry = Registry(tenant)
    per_rule: dict = {}
    wanted: dict[str, set[str]] = {}
    for rule in rules:
        found = []
        field_for = registry.field_for(rule.types)
        for ast in (rule.scope, rule.condition):
            if ast:
                found += [(ref, v) for _p, ref, v in _ast_refs(ast, field_for)]
        found += [("devicerole", v) for v in rule.uplink_roles or ()]
        per_rule[rule.id] = found
        for ref, v in found:
            wanted.setdefault(ref, set()).add(v)
    rows: dict[str, dict] = {}
    for ref, ids in wanted.items():
        rows |= ref_rows(ref, ids, tenant, user)
    out = {}
    for rule in rules:
        out[str(rule.id)] = {
            v: rows.get(v, {"model": ref, "name": None, "color": "", "missing": True})
            for ref, v in per_rule[rule.id]
        }
    return out


class _RuleListSerializer(serializers.ListSerializer):
    """Reads the references of a whole page of rules at once."""

    def to_representation(self, data):
        from django.db.models import Manager

        items = list(data.all() if isinstance(data, Manager) else data)
        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        if tenant is not None:
            from .auto_tags import tagged_counts

            self.context["refs_cache"] = refs_for(items, tenant, request.user)
            self.context["tagged_cache"] = tagged_counts(request, tenant, items)
        return [self.child.to_representation(item) for item in items]


class ComplianceRuleSerializer(serializers.ModelSerializer):
    json_texts = ("uplink_roles",)

    object_type_label = serializers.SerializerMethodField()
    check_type_display = serializers.CharField(
        source="get_check_type_display", read_only=True
    )
    object_type = serializers.CharField(max_length=20, required=False)
    object_types = serializers.ListField(
        child=serializers.CharField(max_length=20), required=False,
    )
    scope = serializers.JSONField(required=False, allow_null=True)
    condition = serializers.JSONField(required=False, allow_null=True)
    refs = serializers.SerializerMethodField()
    #: On a device or VM while it fails the rule (``compliance.auto_tags``).
    fail_tags = TagSerializer(many=True, read_only=True)
    fail_tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="fail_tags", many=True, required=False, write_only=True,
        queryset=Tag.objects.all())
    #: The same while it was checked and passes.
    pass_tags = TagSerializer(many=True, read_only=True)
    pass_tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="pass_tags", many=True, required=False, write_only=True,
        queryset=Tag.objects.all())
    fail_tagged = serializers.SerializerMethodField(
        help_text="How many hosts have the tag for failing, of those you may view. null when "
        "the rule has no such tag."
    )
    pass_tagged = serializers.SerializerMethodField(help_text="The same for the tag for passing.")
    made_from = serializers.SerializerMethodField(
        help_text="The tag rule it was made from with Also not allowed: ``{id, name}``.")
    pack = serializers.SerializerMethodField(
        help_text="The pack this rule was added from ({key, name, edited}), or null.")

    class Meta:
        model = ComplianceRule
        list_serializer_class = _RuleListSerializer
        fields = [
            "id", "name", "description", "remediation", "enabled", "severity",
            "object_type", "object_types", "object_type_label", "scope", "condition",
            "refs", "check_type",
            "check_type_display", "field", "pattern", "tag", "cf_key",
            "eol_fail_on", "coverage_fail_on", "fail_on_unknown", "include_software",
            "vuln_fail_on", "cvss_min", "vuln_version_only", "min_count", "uplink_roles",
            "count_members", *CONFIG_FIELDS, "blocks", "pack", "checked_at", "fail_tags", "fail_tag_ids",
            "pass_tags", "pass_tag_ids", "fail_tagged", "pass_tagged",
            "made_from",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at", "checked_at"]
        # The spaces before the first line say what it is under.
        extra_kwargs = {k: {"trim_whitespace": False} for k in ("config_has", "config_has_not")}

    def get_object_type_label(self, obj) -> str:
        return type_label(obj.types)

    def _tagged(self, obj) -> tuple[int, int]:
        cache = self.context.setdefault("tagged_cache", {})
        if obj.pk not in cache:
            from .auto_tags import tagged_counts

            cache |= tagged_counts(self.context["request"], obj.tenant, [obj])
        return cache[obj.pk]

    def get_fail_tagged(self, obj) -> int | None:
        return self._tagged(obj)[0] if self.context.get("request") and obj.fail_tags.all() else None

    def get_pass_tagged(self, obj) -> int | None:
        return self._tagged(obj)[1] if self.context.get("request") and obj.pass_tags.all() else None

    def get_made_from(self, obj) -> dict | None:
        return {"id": str(obj.tag_rule_id), "name": obj.tag_rule.name} if obj.tag_rule_id \
            else None

    def get_pack(self, obj) -> dict | None:
        return rule_pack(obj)

    def get_refs(self, obj) -> dict:
        cache = self.context.get("refs_cache")
        if cache is not None and str(obj.id) in cache:
            return cache[str(obj.id)]
        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else obj.tenant
        if tenant is None:
            return {}
        user = getattr(request, "user", None) if request is not None else None
        return refs_for([obj], tenant, user).get(str(obj.id), {})

    def validate_object_type(self, value):
        if value not in OBJECT_TYPES:
            raise serializers.ValidationError(
                f"Unknown object type. Pick one of: {', '.join(OBJECT_TYPES)}."
            )
        return value

    def validate_object_types(self, value):
        if not value:
            raise serializers.ValidationError("Pick at least one object type.")
        bad = [t for t in value if t not in OBJECT_TYPES]
        if bad:
            raise serializers.ValidationError(
                f"Unknown object type. Pick from: {', '.join(OBJECT_TYPES)}."
            )
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Each object type once.")
        return value

    def _types(self, attrs) -> list[str]:
        if "object_types" in attrs:
            return list(attrs["object_types"])
        if "object_type" in attrs:
            return [attrs["object_type"]]
        if self.instance is not None:
            return self.instance.types
        raise serializers.ValidationError({"object_types": "Pick at least one object type."})

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # A type error is reported on the key the caller wrote.
        type_key = "object_type" if "object_types" not in attrs and "object_type" in attrs \
            else "object_types"
        types = self._types(attrs)
        attrs["object_types"] = types
        attrs["object_type"] = types[0]
        ct = attrs.get("check_type", getattr(self.instance, "check_type", None))
        get = lambda k: attrs.get(k, getattr(self.instance, k, ""))  # noqa: E731
        if ct in ("required", "forbidden", "regex") and not get("field"):
            raise serializers.ValidationError({"field": "A field name is required."})
        if ct == "regex":
            pat = get("pattern")
            if not pat:
                raise serializers.ValidationError(
                    {"pattern": "A regex pattern is required."}
                )
            # Reject an uncompilable pattern at save time rather than silently
            # failing (returning "no violation") for every object at eval time.
            if problem := patterns.check(pat):
                raise serializers.ValidationError({"pattern": problem})
        if ct == "required_tag" and not get("tag"):
            raise serializers.ValidationError({"tag": "A tag slug is required."})
        if ct == "required_cf" and not get("cf_key"):
            raise serializers.ValidationError({"cf_key": "A custom-field key is required."})
        if ct == "eol_status":
            if not set(types) <= set(EOL_OBJECT_TYPES):
                raise serializers.ValidationError({
                    type_key: "An end-of-life check applies to devices or "
                                    "virtual machines."
                })
            if not get("eol_fail_on"):
                raise serializers.ValidationError(
                    {"eol_fail_on": "Pick what the check fails on."}
                )
            if get("include_software") and get("eol_fail_on") == "unknown":
                raise serializers.ValidationError({
                    "include_software": "Installed software counts when the check "
                                        "fails on end of life or support ending."
                })
        elif attrs.get("include_software"):
            raise serializers.ValidationError(
                {"include_software": "Only an end-of-life check reads installed software."}
            )
        if ct == "coverage":
            if not set(types) <= set(COVERAGE_OBJECT_TYPES):
                raise serializers.ValidationError(
                    {type_key: "A support coverage check applies to devices."}
                )
            if not get("coverage_fail_on"):
                raise serializers.ValidationError(
                    {"coverage_fail_on": "Pick what the check fails on."}
                )
        if ct == "vulnerabilities":
            if not set(types) <= set(VULN_OBJECT_TYPES):
                raise serializers.ValidationError({
                    type_key: "A known vulnerabilities check applies to devices or "
                              "virtual machines."
                })
            if not get("vuln_fail_on"):
                raise serializers.ValidationError(
                    {"vuln_fail_on": "Pick what the check fails on."}
                )
            cvss_min = attrs.get("cvss_min", getattr(self.instance, "cvss_min", None))
            if get("vuln_fail_on") == "cvss":
                if cvss_min is None or not 0 < cvss_min <= 10:
                    raise serializers.ValidationError(
                        {"cvss_min": "A CVSS score from 0.1 to 10."}
                    )
            else:
                attrs["cvss_min"] = None
        elif get("vuln_version_only"):
            attrs["vuln_version_only"] = False
        if ct == "software_target":
            if not set(types) <= set(SOFTWARE_TARGET_OBJECT_TYPES):
                raise serializers.ValidationError({
                    type_key: "A software target check applies to devices or "
                                    "virtual machines."
                })
        if ct in CONNECTION_CHECKS and types != [CONNECTION_OBJECT_TYPE[ct]]:
            raise serializers.ValidationError({
                type_key: "This check applies to "
                          + ("sites." if ct == "single_point" else "devices.")
            })
        self._validate_uplinks(attrs, ct)
        self._validate_expressions(attrs, types, ct)
        self._validate_config(attrs, types, type_key, ct)
        self._check_tags(attrs, types)
        return attrs

    def _validate_uplinks(self, attrs, ct):
        """An uplink check names how many devices and which roles, each the
        tenant's and one the writer may view; other checks hold neither."""
        if ct != "uplinks":
            attrs.update(min_count=None, uplink_roles=[], count_members=False)
            return
        n = attrs.get("min_count", getattr(self.instance, "min_count", None))
        if n is None:
            n = 2
        if not 1 <= n <= 32:
            raise serializers.ValidationError({"min_count": "From 1 to 32."})
        attrs["min_count"] = n
        if "uplink_roles" not in attrs and getattr(self.instance, "uplink_roles", None):
            return
        roles = attrs.get("uplink_roles")
        if not isinstance(roles, list) or not roles:
            raise serializers.ValidationError({"uplink_roles": "Pick at least one role."})
        roles = list(dict.fromkeys(str(r) for r in roles))
        if len(roles) > 50:
            raise serializers.ValidationError({"uplink_roles": "At most 50 roles."})
        if any(not valid_pk(ref_model("devicerole"), r) for r in roles):
            raise serializers.ValidationError({"uplink_roles": "Not a valid id."})
        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        tenant = tenant or getattr(self.instance, "tenant", None)
        if _ref_errors(
            {"kind": "cmp", "field": "role", "cmp": "in", "values": roles},
            self._role_field, tenant, getattr(request, "user", None),
        ):
            raise serializers.ValidationError(
                {"uplink_roles": "Not one of this tenant's device roles."})
        attrs["uplink_roles"] = roles

    def _validate_config(self, attrs, types, type_key, ct):
        """A configuration check: who may write it, on what, and lines without a secret."""
        old = self.instance
        was = old is not None and old.check_type == "config"
        blank = {k: ComplianceRule._meta.get_field(k).default for k in CONFIG_FIELDS}
        if ct != "config":
            if was:
                self._may_write_config(old.types)
            attrs.update(blank)
            return
        now = {k: attrs.get(k, getattr(old, k, blank[k])) for k in CONFIG_FIELDS}
        new = not was or any(now[k] != getattr(old, k) for k in CONFIG_FIELDS)
        if new or types != old.types or attrs.get("scope") != old.scope:
            self._may_write_config([*types, *(old.types if was else ())])
        if not set(types) <= set(CONFIG_OBJECT_TYPES):
            raise serializers.ValidationError({
                type_key: "A configuration check applies to devices or virtual machines."})
        if attrs.get("blocks", getattr(old, "blocks", False)):
            raise serializers.ValidationError({
                "blocks": "A change in Danbyte doesn't change what runs on a device, so this "
                          "check can't block merging."})
        if new and (wrong := config_match.problems(config_match.Asked(
                **{k.removeprefix("config_"): v for k, v in now.items()}))):
            raise serializers.ValidationError({f"config_{k}": v for k, v in wrong.items()})

    def _may_write_config(self, types):
        """Who writes the lines, or picks what they are tried on, can read a secret from
        who passes: ``community a*``, then ``community b*``. So they have to be allowed to
        read all configurations. At one site, or some rows, isn't enough."""
        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        if tenant is None or not _reads_configs(request.user, tenant, types):
            raise serializers.ValidationError({"check_type": [_needs_config(types)]})

    @staticmethod
    def _role_field(_key):
        from core.expressions import FieldDef

        return FieldDef(key="role", label="Device role", kind="ref", ref="devicerole")

    def _validate_expressions(self, attrs, types, ct):
        """Scope and conditions: known fields of the chosen types, operators
        their kinds take, typed values, references the tenant owns, patterns
        PostgreSQL compiles, inside the size limits. Errors carry the path of
        the offending node."""
        from .fields import Registry

        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        if tenant is None and self.instance is not None:
            tenant = self.instance.tenant
        user = getattr(request, "user", None) if request is not None else None
        registry = Registry(tenant)
        field_for = registry.field_for(types)
        errors = {}
        for key in ("scope", "condition"):
            ast = attrs[key] if key in attrs else getattr(self.instance, key, None)
            if key == "condition" and ct != "expression":
                attrs["condition"] = None
                continue
            if _is_blank_ast(ast):
                if key == "condition":
                    errors[key] = [{"path": "", "detail": "Add a condition."}]
                attrs[key] = None
                continue
            try:
                clean = validate_expression(ast, field_for, _value_check)
            except ExpressionError as exc:
                errors[key] = exc.errors
                continue
            # The references and patterns are checked when written: an edit
            # that leaves the tree alone (a description, the severity) is not
            # refused over a site the editor cannot see.
            problems = (
                _ref_errors(clean, field_for, tenant, user) + _regex_errors(clean)
                + not_seen(clean, lambda slug: user is None or rbac.has_action(
                    user, tenant, slug, "view"), types) + not_on(clean, types)
                if key in attrs or self.instance is None else []
            )
            if problems:
                errors[key] = problems
                continue
            attrs[key] = clean
        if errors:
            raise serializers.ValidationError(errors)

    #: What an edit may touch without changing which hosts get the tags.
    _WORDS = {"name", "description", "remediation", "severity", "blocks"}

    def _check_tags(self, attrs, types):
        """Tags while failing: what somebody may set by hand, on kinds of hosts they may
        change, and no tag that gives access."""
        from . import auto_tags
        from .tag_uses import doors_of, refused

        old = self.instance
        picked = {k: attrs.get(k, list(getattr(old, k).all()) if old else [])
                  for k in ("fail_tags", "pass_tags")}
        tags = [*picked["fail_tags"], *picked["pass_tags"]]
        if not tags:
            return
        if old and all(set(v) == set(getattr(old, k).all()) for k, v in picked.items()) and all(
                k in self._WORDS or k in picked or v == getattr(old, k)
                for k, v in attrs.items()):
            return
        both = {t.name for t in picked["fail_tags"]} & {t.name for t in picked["pass_tags"]}
        if both:
            raise serializers.ValidationError({"pass_tag_ids": [
                f"{', '.join(sorted(both))} can't say both that it fails and that it passes."]})
        check = attrs.get("check_type", getattr(old, "check_type", ""))
        if picked["pass_tags"] and check not in auto_tags.KNOWS_PASSED:
            raise serializers.ValidationError({"pass_tag_ids": [
                "This check also passes hosts it knows too little about, so a tag for "
                "passing would say too much. Use conditions instead."]})
        request = self.context.get("request")
        tenant, user = _get_active_tenant(request), request.user
        hosts = [t for t in types if t in auto_tags.HOSTS]
        problems = []
        if old and old.tag_rule_id:
            # It sets the tag of the hosts that fail. Those that pass may have another.
            name = old.tag_rule.name
            theirs = {t for s in old.tag_rule.steps.all() for t in s.tags.all()}
            if picked["fail_tags"]:
                problems.append(f"The tag rule {name} already sets a tag for it.")
            elif same := ", ".join(sorted(t.name for t in theirs & {*picked["pass_tags"]})):
                problems.append(f"The tag rule {name} sets {same} on the hosts that fail.")
        if not hosts:
            problems.append("Only devices and virtual machines get tags.")
        for slug in ("tag", *hosts):
            if not rbac.has_action(user, tenant, slug, "change"):
                problems.append(
                    "This rule sets tags. You need the right to change tags and the hosts it "
                    "looks at.")
                break
        problems += [refused(t, doors) for t in tags if (doors := doors_of(t))]
        shell = ComplianceRule(
            pk=old.pk if old else None, tenant=tenant,
            **{k: attrs.get(k, getattr(old, k, None)) for k in ("scope", "condition")},
            tag=attrs.get("tag", getattr(old, "tag", "")) or "")
        chain = auto_tags.chained(shell, [t.pk for t in tags])
        if chain:
            names = ", ".join(t.name for t in Tag.objects.filter(pk__in=chain).order_by("name"))
            problems.append(f"{names}: one rule would set it and another asks for it.")
        if problems:
            raise serializers.ValidationError({
                "fail_tag_ids" if picked["fail_tags"] else "pass_tag_ids": problems})
        attrs["fail_tags_by"] = user

    @staticmethod
    def _tag_names(rule) -> dict:
        return {k: sorted(getattr(rule, k).values_list("name", flat=True))
                for k in ("fail_tags", "pass_tags")}

    def _settle_tags(self, rule, before):
        from . import auto_tags

        now = self._tag_names(rule)
        if rule.enabled:
            auto_tags.trim(rule)
            if any(now.values()):
                auto_tags.request_rule(rule)
        else:
            auto_tags.release(rule)
        from audit.bulk import log_field_change

        for name, tags in now.items():
            log_field_change(rule, name, before.get(name, []), tags)

    def save(self, **kwargs):
        # The rule and its tags, or neither.
        with transaction.atomic():
            return super().save(**kwargs)

    def create(self, validated_data):
        rule = super().create(validated_data)
        self._settle_tags(rule, {})
        if rule.check_type in CONNECTION_CHECKS:
            request_run(rule.tenant_id)
        return rule

    def update(self, instance, validated_data):
        """A type taken off the rule takes its triage rows with it, each
        deleted through the model so the change log records it."""
        from .models import ComplianceTriage

        before = set(instance.types)
        names = self._tag_names(instance)
        if instance.tag_rule_id and any(
                k in validated_data and validated_data[k] != getattr(instance, k)
                for k in ("scope", "condition", "object_types", "check_type")):
            # It looks for something else now: a rule of its own.
            instance.tag_rule = None
        rule = super().update(instance, validated_data)
        self._settle_tags(rule, names)
        if rule.check_type in CONNECTION_CHECKS:
            request_run(rule.tenant_id)
        removed = before - set(rule.types)
        if removed:
            ComplianceTriage.objects.filter(rule=rule, object_type__in=removed).delete()
        return rule


def _reads_configs(user, tenant, types) -> bool:
    """Whether ``user`` may read every configuration of ``types`` in the tenant."""
    return all(rbac.row_filter(user, tenant, slug, "view_config") is True
               for slug in {*types} & {*CONFIG_OBJECT_TYPES})


def _needs_config(types) -> str:
    return "You need view config on all devices to write this check." \
        if "virtualmachine" not in types else \
        "You need view config on all devices and virtual machines to write this check."


class ComplianceRuleViewSet(TenantScopedViewSet):
    queryset = ComplianceRule.objects.all().select_related("tag_rule").prefetch_related(
        "fail_tags", "pass_tags").order_by(
        "object_type", "name")
    serializer_class = ComplianceRuleSerializer
    # The preview checks add-or-change itself: it saves nothing, so the gate
    # only asks that the caller sees rules at all.
    rbac_action_map = {"preview": "view", "results": "view", "violations": "view",
                       "config_lines": "view", "try_config": "view"}

    @action(detail=True, methods=["get"], url_path="violations")
    def violations(self, request, pk=None):
        """Evaluate just this rule → the objects it currently fails.

        Powers the rule detail page's Results tab. Reuses the same live engine
        as the global evaluate, scoped to one rule (and the active tenant via
        the queryset)."""
        rule = self.get_object()
        connected = rule.check_type in CONNECTION_CHECKS
        # A connection rule's rows are read a page at a time from ``results``.
        result = evaluate(rule.tenant, rules=[rule], scope=_view_scope(request, rule.tenant),
                          **({"list_cap": 0} if connected else {}))
        result.pop("failing_objects", None)
        summary = next(iter(result["rules"]), None)
        # Each type's failing rows with its *real* serializer, so the page
        # draws the genuine per-type table (all its columns), not an id + repr.
        by_type = _serialize_violating_objects(rule, result["violations"], request)
        types = rule.types
        return Response({
            "rule": {
                "id": str(rule.id),
                "name": rule.name,
                "severity": rule.severity,
                "object_type": rule.object_type,
                "object_types": types,
                "object_type_label": type_label(types),
                "enabled": rule.enabled,
            },
            "violations": result["violations"],
            "objects": by_type.get(types[0], []) if len(types) == 1 else [],
            "objects_by_type": by_type,
            "total": summary["violations"] if summary else 0,
            # The rule's whole counts, triage included, and when they were taken.
            "result": summary,
            "evaluated_at": result["evaluated_at"],
        })

    @extend_schema(
        summary="What a connection rule found for each object",
        tags=["compliance"],
        parameters=[OpenApiParameter(
            name="state", type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
            description="failed, unknown or passed.")],
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="count, counts per state, checked_at and results: "
                        "[{object_type, object_id, object_repr, site_id, site_name, state, "
                        "detail, link}]. Of a configuration rule also waiting, the number to "
                        "be read, and source and config_at of each result.",
        ),
    )
    @action(detail=True, methods=["get"], url_path="results")
    def results(self, request, pk=None):
        """The stored results of an uplink, power or single-point-of-failure
        rule, one page at a time and one state at a time. The rows, and the
        counts over them, are what the caller may view."""
        from .connections import link_for, sentences
        from .engine import Plan, _models, _site_of
        from .models import ComplianceResult

        rule = self.get_object()
        if asks_hosts(rule):
            return self._host_results(rule, request)
        if rule.check_type == "config":
            return self._config_results(rule, request)
        if rule.check_type not in CONNECTION_CHECKS:
            raise serializers.ValidationError({"detail": "This rule keeps no results."})
        states = list(ComplianceResult.State.values)
        state = request.query_params.get("state") or "failed"
        if state not in states:
            raise serializers.ValidationError({"state": f"One of {', '.join(states)}."})
        object_type = CONNECTION_OBJECT_TYPE[rule.check_type]
        model = _models()[object_type]
        plan = Plan(rule.tenant, [rule])
        rows = ComplianceResult.objects.filter(rule=rule)
        if plan.error(rule) or plan.not_checked(rule):
            rows = rows.none()
        qs = rbac.restrict_queryset(
            model.objects.filter(tenant=rule.tenant), request.user, rule.tenant,
            object_type, "view")
        q = (request.query_params.get("search") or "").strip()
        if q:
            qs = qs.filter(name__icontains=q)
        shown = {
            s: qs.filter(pk__in=rows.filter(state=s).values("object_id")) for s in states
        }
        counts = {s: found.count() for s, found in shown.items()}
        if object_type != "site":
            shown[state] = shown[state].select_related("site")
        page = self.paginate_queryset(shown[state].order_by("name", "pk"))
        facts = dict(rows.filter(object_id__in=[o.pk for o in page])
                     .values_list("object_id", "facts"))
        text = sentences(
            rule.tenant, [(rule, o.pk, state, facts.get(o.pk, {})) for o in page],
            _view_scope(request, rule.tenant))
        out = []
        for o in page:
            site_id, site_name = _site_of(object_type, o)
            out.append({
                "object_type": object_type, "object_id": str(o.pk),
                "object_repr": str(o)[:120], "site_id": site_id, "site_name": site_name,
                "state": state, "detail": text[rule.id, str(o.pk)],
                "link": link_for(rule, o.pk),
            })
        response = self.get_paginated_response(out)
        response.data["counts"] = counts
        response.data["checked_at"] = rule.checked_at
        return response

    def _config_results(self, rule, request):
        """``results`` of a rule on configurations. Everything in its scope is one of the
        three: what nobody looked at yet, or can't, is unknown."""
        from django.db import DatabaseError

        from .engine import Plan, _models, _query_error, _site_of, statement_timeout
        from .installed import TooBroad

        p, states = request.query_params, (
            config_match.FAILED, config_match.UNKNOWN, config_match.PASSED)
        state, t = p.get("state") or "failed", p.get("object_type") or rule.types[0]
        if state not in states:
            raise serializers.ValidationError({"state": f"One of {', '.join(states)}."})
        if t not in rule.types:
            raise serializers.ValidationError({"object_type": "Not one of the rule's types."})
        plan = Plan(rule.tenant, [rule])
        error = plan.error(rule)
        inside = rbac.restrict_queryset(
            _models()[t].objects.filter(tenant=rule.tenant), request.user, rule.tenant, t, "view")
        q = (p.get("search") or "").strip()
        if q:
            inside = inside.filter(name__icontains=q)
        if error or not rule.enabled:
            inside = inside.none()
        elif (scope_q := plan.scope_q(rule, t)) is not None:
            inside = inside.filter(scope_q)
        rows = {s: inside.none() for s in states} | {"unknown": inside} \
            if plan.not_checked(rule) else config_rules.stored(rule, t, inside)
        try:
            with statement_timeout():
                counts = {s: found.count() for s, found in rows.items()}
                waiting = config_rules.waiting(rule, t, inside).count()
                page = self.paginate_queryset(
                    rows[state].select_related("site").order_by("name", "pk"))
        except (DatabaseError, TooBroad) as exc:
            raise serializers.ValidationError({"detail": _query_error(exc)}) from exc
        seen = config_rules.seen(rule.tenant, [(rule, t, o.pk) for o in page])
        out = []
        for o in page:
            site_id, site_name = _site_of(t, o)
            one = seen[rule.pk, o.pk]
            out.append({
                "object_type": t, "object_id": str(o.pk), "object_repr": str(o)[:120],
                "site_id": site_id, "site_name": site_name, "state": state,
                "detail": one.detail, "source": one.source, "config_at": one.config_at,
                "link": _link(rule, t, o)})
        response = self.get_paginated_response(out)
        response.data |= {"counts": counts, "waiting": waiting, "checked_at": None,
                          "error": error}
        return response

    @extend_schema(
        summary="The lines a configuration rule found on one object",
        tags=["compliance"],
        parameters=[
            OpenApiParameter(name="object_type", type=OpenApiTypes.STR,
                             location=OpenApiParameter.QUERY, required=True,
                             description="device or virtualmachine."),
            OpenApiParameter(name="object_id", type=OpenApiTypes.UUID,
                             location=OpenApiParameter.QUERY, required=True,
                             description="The device or virtual machine.")],
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="state (failed, unknown or passed), detail, source (oxidized, report "
                        "or stored), config_at, missing and extra: [{in, line, n}] with "
                        "missing_count and extra_count (one of missing that has "
                        "now is there with another value, at line n), absent: [{in, line}] for lines of the "
                        "rule with others under them that aren't there, and blocks: {of, "
                        "failed} or null. Passwords and keys read •••. Needs view config on "
                        "the object."),
    )
    @action(detail=True, methods=["get"], url_path="config-lines")
    def config_lines(self, request, pk=None):
        """The lines that are missing and the ones that must go, as they were found when
        the configuration was last read."""
        from .engine import Plan, _models, config_seen_for

        rule = self.get_object()
        if rule.check_type != "config":
            raise serializers.ValidationError({"detail": "This rule keeps no lines."})
        t, object_id = request.query_params.get("object_type"), request.query_params.get(
            "object_id")
        if t not in rule.types:
            raise serializers.ValidationError({"object_type": "One of the rule's types."})
        model = _models()[t]
        obj = rbac.restrict_queryset(
            model.objects.filter(tenant=rule.tenant), request.user, rule.tenant, t, "view",
        ).filter(pk=object_id).first() if valid_pk(model, object_id) else None
        if obj is None:
            return Response({"detail": "Not found."}, status=404)
        if not rbac.can_act_on(request.user, rule.tenant, t, "view_config", obj):
            return Response({"detail": f"Seeing these lines needs view config on the "
                                       f"{'device' if t == 'device' else 'virtual machine'}."},
                            status=403)
        plan = Plan(rule.tenant, [rule])
        error, why = plan.error(rule), plan.not_checked(rule)
        found = [] if error or why else config_seen_for(plan, [rule], t, obj)
        if not (error or why or found):
            return Response({"detail": "The rule isn't for this object."}, status=404)
        one = found[0][1] if found else None
        if one is None:
            one = config_rules.Seen(rule, None, None)
            one.why = error or why
        return Response(config_rules.lines_for(one))

    def _host_results(self, rule, request):
        """``results`` of a rule on software or services, worked out now: also the
        hosts nobody read, which are neither failed nor passed."""
        from django.db import DatabaseError

        from .engine import Plan, _models, _query_error, _site_of, found_details, statement_timeout
        from .installed import TooBroad

        p = request.query_params
        state = p.get("state") or "failed"
        if state not in ("failed", "unknown", "passed"):
            raise serializers.ValidationError({"state": "One of failed, unknown, passed."})
        t = p.get("object_type") or rule.types[0]
        if t not in rule.types:
            raise serializers.ValidationError({"object_type": "Not one of the rule's types."})
        scope = _view_scope(request, rule.tenant)
        plan = Plan(rule.tenant, [rule])
        base = _models()[t].objects.filter(tenant=rule.tenant)
        shown = scope(t, base)
        shown = base if shown is None else base.filter(pk__in=shown.order_by().values("pk"))
        q = (p.get("search") or "").strip()
        if q:
            shown = shown.filter(name__icontains=q)
        error = plan.error(rule)
        try:
            with statement_timeout():
                rows = {s: shown.none() for s in ("failed", "unknown", "passed")}
                if not error:
                    inside, _outside = plan.both(rule.scope, t)
                    passes, _fails = plan.both(rule.condition, t)
                    failing, unsure = plan.split(rule, t, shown)
                    rows = {"failed": failing, "unknown": unsure,
                            "passed": shown.filter(inside).filter(passes)}
                counts = {s: found.count() for s, found in rows.items()}
                page = self.paginate_queryset(
                    rows[state].select_related("site").order_by("name", "pk"))
        except (DatabaseError, TooBroad) as exc:
            raise serializers.ValidationError({"detail": _query_error(exc)}) from exc
        text = found_details(
            rule.tenant, [(rule, t, o.pk) for o in page], scope.may_view,
        ) if state != "unknown" else {
            (rule.id, str(pk)): why for pk, why in why_not_read(
                rule.tenant, t, rule, [o.pk for o in page], scope.may_view).items()}
        out = []
        for o in page:
            site_id, site_name = _site_of(t, o)
            out.append({
                "object_type": t, "object_id": str(o.pk), "object_repr": str(o)[:120],
                "site_id": site_id, "site_name": site_name, "state": state,
                "detail": text.get((rule.id, str(o.pk)), ""),
                "link": _link(rule, t, o)})
        response = self.get_paginated_response(out)
        response.data |= {"counts": counts, "checked_at": None, "error": error}
        return response

    @extend_schema(
        summary="Try a rule before saving it: counts and a sample per type",
        tags=["compliance"],
        request=ComplianceRuleSerializer,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="by_type: {type: {in_scope, failing, sample}}, error and "
                        "not_checked.",
        ),
    )
    @action(detail=False, methods=["post"], url_path="preview")
    def preview(self, request):
        """The rule in the body (name optional), judged against what the
        caller may view - never more, or an expression would count hidden
        rows. Needs ``compliancerule.add`` or ``change``."""
        tenant = self._tenant_or_403()
        if not (rbac.has_action(request.user, tenant, "compliancerule", "add")
                or rbac.has_action(request.user, tenant, "compliancerule", "change")):
            return Response(
                {"detail": "compliancerule.add or compliancerule.change required."},
                status=403,
            )
        data = dict(request.data.items())
        data["name"] = data.get("name") or "Preview"
        ser = self.get_serializer(data=data)
        ser.is_valid(raise_exception=True)
        return Response(self._try(ser))

    @extend_schema(
        summary="Read a draft of a rule that has names in it, and try it",
        tags=["compliance"], request=OpenApiTypes.OBJECT,
        responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
            "ok, body (the rule with ids), refs, problems: [{path, detail, options}], "
            "preview, new_tags: [{name, field, step}] that are not made yet, may_add_tags, "
            "used_tags: [{asked, tag}] and open: what the rule still needs.")))
    @action(detail=False, methods=["post"], url_path="draft")
    def draft(self, request):
        """``{rule, id?}``: a rule whose devices roles, tags, VLANs and so on may be
        names. Each is looked up among what the caller may view. The rule is then
        checked as when it is saved, and tried. Nothing is saved."""
        from .drafts import COMPLIANCE, read

        return Response(read(self, COMPLIANCE, request.data, lambda ser, _old: self._try(ser)))

    @extend_schema(
        summary="Try a configuration rule on one device, without saving",
        tags=["compliance"], request=OpenApiTypes.OBJECT,
        responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
            "As config-lines, plus present: the lines that must be there and are, as the "
            "device has them, present_count, and in_scope. Passwords and keys read •••. "
            "Needs add or change on compliance rules, and view config on all devices.")))
    @action(detail=False, methods=["post"], url_path="try-config")
    def try_config(self, request):
        """``{rule, object_type, object_id}``: reads the object's configuration now and
        says what the rule finds. The rule is checked as when it is saved."""
        from .engine import Plan, _models

        tenant = self._tenant_or_403()
        if not (rbac.has_action(request.user, tenant, "compliancerule", "add")
                or rbac.has_action(request.user, tenant, "compliancerule", "change")):
            return Response(
                {"detail": "compliancerule.add or compliancerule.change required."}, status=403)
        body = request.data.get("rule")
        if not isinstance(body, dict):
            raise serializers.ValidationError({"rule": ["The rule as an object."]})
        ser = self.get_serializer(data={**body, "name": body.get("name") or "Try"})
        ser.is_valid(raise_exception=True)
        fields = {k: v for k, v in ser.validated_data.items()
                  if k not in ("fail_tags", "pass_tags", "fail_tags_by")}
        rule = ComplianceRule(tenant=tenant, **fields)
        if rule.check_type != "config":
            raise serializers.ValidationError({"rule": ["This is no configuration rule."]})
        t, pk = request.data.get("object_type"), request.data.get("object_id")
        if t not in rule.types:
            raise serializers.ValidationError({"object_type": "One of the rule's types."})
        model = _models()[t]
        obj = rbac.restrict_queryset(
            model.objects.filter(tenant=tenant), request.user, tenant, t, "view",
        ).filter(pk=pk).first() if valid_pk(model, pk) else None
        if obj is None:
            return Response({"detail": "Not found."}, status=404)
        if not rbac.can_act_on(request.user, tenant, t, "view_config", obj):
            return Response({"detail": "This needs view config on the object."}, status=403)
        plan = Plan(tenant, [rule])
        if error := plan.error(rule):
            raise serializers.ValidationError({"detail": error})
        q = plan.scope_q(rule, t)
        inside = q is None or model.objects.filter(pk=obj.pk).filter(q).exists()
        one, answer = config_rules.try_on(rule, t, obj)
        return Response({**config_rules.lines_for(one, answer), "in_scope": inside})

    def _try(self, ser) -> dict:
        request, tenant = self.request, self._tenant_or_403()
        fields = {k: v for k, v in ser.validated_data.items()
                  if k not in ("fail_tags", "pass_tags", "fail_tags_by")}
        rule = ComplianceRule(tenant=tenant, **fields)

        def universe(object_type, qs):
            return rbac.restrict_queryset(
                qs, request.user, tenant, qs.model._meta.model_name, "view"
            )

        return preview_rule(tenant, rule, universe)


@extend_schema(
    summary="Evaluate enabled compliance rules against current data",
    tags=["compliance"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="severity",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated severities (critical,warning,info).",
        ),
        OpenApiParameter(
            name="object_type",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated object types (device,prefix,…).",
        ),
        OpenApiParameter(
            name="rule",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="A rule id (or 'config-drift').",
        ),
        OpenApiParameter(
            name="object",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="An object id (e.g. one device).",
        ),
        OpenApiParameter(
            name="q",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Case-insensitive substring over object repr + rule name.",
        ),
        OpenApiParameter(
            name="site",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated site ids; 'none' for objects without a site.",
        ),
        OpenApiParameter(
            name="tag",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated tag slugs; an object with any of them.",
        ),
        OpenApiParameter(
            name="state",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated triage states (open,acknowledged,snoozed).",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "Per-rule summary, flat violations list, total_violations, "
            "objects_in_violation and facets."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def compliance_evaluate(request):
    """Evaluate enabled rules against current data → violations.

    Optional query params narrow the flat ``violations`` list (the per-rule
    ``rules`` summary and ``total_violations`` always reflect the full,
    unfiltered evaluation):

    - ``severity``    - comma-separated severities (critical,warning,info)
    - ``object_type`` - comma-separated object types (device,prefix,…)
    - ``rule``        - a rule id (or ``config-drift``)
    - ``object``      - an object id (e.g. one device)
    - ``q``           - case-insensitive substring over object repr + rule name
    """
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"rules": [], "violations": [], "total_violations": 0})
    if not rbac.has_action(request.user, tenant, "compliancerule", "view"):
        return Response({"detail": "compliancerule.view required."}, status=403)
    scope = _view_scope(request, tenant)
    result = evaluate(tenant, scope=scope)
    _append_config_drift(result, tenant, scope)
    result["objects_in_violation"] = len(result.pop("failing_objects"))
    result["facets"] = _facets(result["violations"], result.pop("tags"))
    result["violations"] = _filter_violations(result["violations"], request)
    return Response(result)


def _view_scope(request, tenant):
    """The ``scope`` for :func:`evaluate`: each type's rows cut to what the
    caller may view of it, None when that is every row. A compliance grant
    says which rules fail, not which objects fail them."""
    def scope(object_type, qs):
        slug = qs.model._meta.model_name
        if rbac.row_filter(request.user, tenant, slug, "view") is True:
            return None
        return rbac.restrict_queryset(qs, request.user, tenant, slug, "view")

    scope.may_view = lambda slug: rbac.has_action(request.user, tenant, slug, "view")
    return scope


def _csv(value: str | None) -> set[str]:
    return {v for v in (value or "").split(",") if v}


def _filter_violations(violations: list[dict], request) -> list[dict]:
    """Apply the evaluate endpoint's optional query-param filters. Values
    within one parameter are ORed; parameters are ANDed."""
    p = request.query_params
    severities = _csv(p.get("severity"))
    types = _csv(p.get("object_type"))
    rule_ids = _csv(p.get("rule"))
    object_id = p.get("object") or ""
    sites = _csv(p.get("site"))
    tags = _csv(p.get("tag"))
    states = _csv(p.get("state"))
    needle = (p.get("q") or "").strip().lower()

    def keep(v: dict) -> bool:
        if severities and v["severity"] not in severities:
            return False
        if types and v["object_type"] not in types:
            return False
        if rule_ids and v["rule_id"] not in rule_ids:
            return False
        if object_id and v["object_id"] != object_id:
            return False
        if sites and (v.get("site_id") or "none") not in sites:
            return False
        if tags and not tags.intersection(v.get("tags") or ()):
            return False
        if states and v.get("state", "open") not in states:
            return False
        if needle and needle not in v["object_repr"].lower() \
                and needle not in v["rule_name"].lower():
            return False
        return True

    if not (severities or types or rule_ids or object_id or sites or tags
            or states or needle):
        return violations
    return [v for v in violations if keep(v)]


_SEVERITY_ORDER = ("critical", "warning", "info")
_STATE_LABELS = {"open": "Open", "acknowledged": "Acknowledged", "snoozed": "Snoozed"}


def _facets(violations: list[dict], tag_info: dict) -> dict:
    """Value counts over the violations the caller may see, for the
    Violations tab's filter rail: one list of ``{value, label, count}`` per
    facet, most frequent first (severity and state in their own order)."""
    from collections import Counter

    rule = Counter()
    rule_label = {}
    sev = Counter()
    otype = Counter()
    otype_label = {}
    site = Counter()
    site_label = {}
    tag = Counter()
    state = Counter()
    for v in violations:
        rule[v["rule_id"]] += 1
        rule_label[v["rule_id"]] = v["rule_name"]
        sev[v["severity"]] += 1
        otype[v["object_type"]] += 1
        otype_label[v["object_type"]] = v["object_type_label"]
        sid = v.get("site_id") or "none"
        site[sid] += 1
        site_label[sid] = v.get("site_name") or "No site"
        for t in v.get("tags") or ():
            tag[t] += 1
        state[v.get("state", "open")] += 1

    def ranked(counter, labels):
        return [
            {"value": k, "label": labels.get(k, k), "count": n}
            for k, n in sorted(counter.items(), key=lambda kv: (-kv[1], labels.get(kv[0], kv[0])))
        ]

    return {
        "severity": [
            {"value": s, "label": s.capitalize(), "count": sev[s]}
            for s in _SEVERITY_ORDER if sev[s]
        ],
        "state": [
            {"value": s, "label": label, "count": state[s]}
            for s, label in _STATE_LABELS.items() if state[s]
        ],
        "rule": ranked(rule, rule_label),
        "object_type": ranked(otype, otype_label),
        "site": ranked(site, site_label),
        "tag": [
            {
                **row,
                "id": tag_info.get(row["value"], {}).get("id"),
                "color": tag_info.get(row["value"], {}).get("color", ""),
                "text_color": tag_info.get(row["value"], {}).get("text_color", ""),
            }
            for row in ranked(tag, {k: i["name"] for k, i in tag_info.items()})
        ],
    }


@extend_schema(
    summary="One device's compliance status (failing rules or all-clear)",
    tags=["compliance"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "The device, an all_clear flag, total, and the failed rules with "
            "their remediation guides."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def compliance_device_status(request, device_id):
    """One device's compliance status: the rules it currently fails (with
    their remediation guides), or an all-clear flag. The same as
    ``compliance/objects/device/<id>/``, with the device under ``device``."""
    answer = _status_of(request, "device", device_id)
    if "object" in answer.data:
        answer.data["device"] = {k: answer.data["object"][k] for k in ("id", "name")}
    return answer


@extend_schema(
    summary="The compliance status of one object (failing rules or all-clear)",
    tags=["compliance"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "The object, an all_clear flag, total, and the failed rules with "
            "their remediation guides."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def compliance_object_status(request, object_type, pk):
    """Judges this one object, so it is right however many others fail:
    ``compliance/evaluate/`` lists only the first violations of a big tenant."""
    if object_type not in OBJECT_TYPES:
        return Response({"detail": "Not found."}, status=404)
    return _status_of(request, object_type, pk)


@extend_schema(
    summary="Where the configuration rules fail in one object's configuration",
    tags=["compliance"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "text_id of the configuration that was checked: the line numbers are for "
            "a text with the same text_id only. source (oxidized, report or stored) "
            "whose newest text is checked, why there is nothing to say of it, unknown "
            "(how many rules nobody knows), and the failed rules: [{id, name, severity, "
            "extra: [line], under: [[line, [index in texts]]], "
            "other: [[line, [index in texts of what it must be]]], top: [index in texts], "
            "texts: [{in, line}], more}]. Passwords and keys read •••. Needs view config "
            "on the object."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def compliance_config_marks(request, object_type, pk):
    """For the text on the object's Configuration tab: all rules in one answer."""
    from .fields import model_for

    if object_type not in CONFIG_OBJECT_TYPES:
        return Response({"detail": "Not found."}, status=404)
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    if not rbac.has_action(request.user, tenant, "compliancerule", "view"):
        return Response({"detail": "compliancerule.view required."}, status=403)
    obj = rbac.restrict_queryset(
        model_for(object_type).objects.filter(tenant=tenant), request.user, tenant,
        object_type, "view").filter(pk=pk).first()
    if obj is None:
        return Response({"detail": "Not found."}, status=404)
    if not rbac.can_act_on(request.user, tenant, object_type, "view_config", obj):
        return Response({"detail": "Needs view config on the object."}, status=403)
    rules = rbac.restrict_queryset(
        config_rules.rules_of(tenant.pk), request.user, tenant, "compliancerule", "view")
    return Response(config_rules.marks_on(tenant, object_type, obj, rules.order_by("name")))


def _status_of(request, object_type: str, pk) -> Response:
    """Requires ``compliancerule.view`` plus row-scoped visibility of the object
    itself - one outside the caller's constraints 404s (non-leaking)."""
    from .fields import model_for

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    if not rbac.has_action(request.user, tenant, "compliancerule", "view"):
        return Response({"detail": "compliancerule.view required."}, status=403)
    model = model_for(object_type)
    qs = rbac.restrict_queryset(
        model.objects.filter(tenant=tenant), request.user, tenant,
        model._meta.model_name, "view")
    obj = qs.filter(pk=pk).first()
    if obj is None:
        return Response({"detail": "Not found."}, status=404)

    failed = evaluate_for_object(tenant, object_type, obj)
    scope = _view_scope(request, tenant)
    connected = connection_details(
        tenant, [(rule, object_type, obj.pk) for rule in failed], scope)
    undecided = connection_results_for(tenant, obj.pk, "unknown")
    undecided_text = sentences(
        tenant, [(rule, obj.pk, "unknown", facts) for rule, facts in undecided], scope)
    refs = refs_for(failed, tenant, request.user) if failed else {}
    violations = [
        {
            "rule_id": str(rule.id),
            "rule_name": rule.name,
            "severity": rule.severity,
            "description": rule.description,
            "remediation": rule.remediation,
            **_check_fields(rule, refs),
            "detail": connected.get((rule.id, str(obj.pk))) or detail_for(
                rule, obj, may_view=scope.may_view),
            "link": _link(rule, object_type, obj),
        }
        for rule in failed
    ]
    if object_type == "device" and _device_has_config_drift(tenant, obj):
        violations.append(
            {
                "rule_id": CONFIG_DRIFT_RULE_ID,
                "rule_name": "Config drift",
                "severity": "warning",
                "description": "The device's live configuration has drifted "
                               "from its intended (IaC) configuration.",
                "remediation": "",
                "check_type": "",
                "field": "",
                "pattern": "",
                "tag": "",
                "cf_key": "",
            }
        )
    return Response(
        {
            "object": {"id": str(obj.pk), "name": str(obj)[:120] or str(obj.pk),
                       "object_type": object_type},
            "all_clear": not violations,
            "total": len(violations),
            "violations": violations,
            # Rules for its type with nothing to judge on: neither passed nor
            # failed.
            "not_checked": [
                {"rule_id": str(rule.id), "rule_name": rule.name, "reason": why}
                for rule, why in not_checked_for(tenant, object_type)
            ],
            # Connection rules that could not tell from what is documented, and
            # configuration rules that have nothing to look at.
            "unknown": [
                {"rule_id": str(rule.id), "rule_name": rule.name,
                 "check_type": rule.check_type,
                 "detail": undecided_text[rule.id, str(obj.pk)]}
                for rule, _facts in undecided
            ] + [
                {"rule_id": str(rule.id), "rule_name": rule.name,
                 "check_type": rule.check_type, "detail": why}
                for rule, why in config_not_known_for(tenant, object_type, obj)
            ] + [
                {"rule_id": str(rule.id), "rule_name": rule.name,
                 "check_type": rule.check_type, "detail": why_not_read(
                     tenant, object_type, rule, [obj.pk], scope.may_view).get(obj.pk, "")}
                for rule in not_read_for(tenant, object_type, obj)
            ],
        }
    )


def _check_fields(rule, refs: dict) -> dict:
    """What a page needs to put a rule's check into words."""
    return {
        "check_type": rule.check_type,
        "field": rule.field,
        "pattern": rule.pattern,
        "tag": rule.tag,
        "cf_key": rule.cf_key,
        "eol_fail_on": rule.eol_fail_on,
        "coverage_fail_on": rule.coverage_fail_on,
        "fail_on_unknown": rule.fail_on_unknown,
        "vuln_fail_on": rule.vuln_fail_on,
        "cvss_min": rule.cvss_min,
        "vuln_version_only": rule.vuln_version_only,
        "min_count": rule.min_count,
        "uplink_roles": rule.uplink_roles,
        "count_members": rule.count_members,
        "object_types": rule.types,
        "scope": rule.scope,
        "condition": rule.condition,
        "refs": refs.get(str(rule.id), {}),
        **{name: getattr(rule, name) for name in CONFIG_FIELDS},
    }


def _device_has_config_drift(tenant, device) -> bool:
    """Mirror of :func:`_append_config_drift` for a single device."""
    try:
        from integrations.models import DeviceConfigState
    except Exception:  # noqa: BLE001
        return False
    return DeviceConfigState.objects.filter(
        tenant=tenant, device=device, status="drift"
    ).exists()


# Synthetic rule id for IaC config drift - not a real ComplianceRule. The
# frontend recognises it to route the badge/link to the Config-drift page.
CONFIG_DRIFT_RULE_ID = "config-drift"


def _append_config_drift(result: dict, tenant, scope=None) -> None:
    """Surface drifted devices as synthetic compliance violations so a drifted
    device gets the same ⚠ marker (and Compliance-page row) as a rule violation.

    Naturally opt-in: only devices a runner has reported as drifted appear, so
    tenants that don't use IaC drift see nothing. Best-effort - never breaks the
    evaluation if the integrations app/table isn't there.
    """
    try:
        from integrations.models import DeviceConfigState
    except Exception:  # noqa: BLE001
        return
    from api.models import Device

    drifted = (
        DeviceConfigState.objects.filter(tenant=tenant, status="drift")
        .select_related("device__site")
        .prefetch_related("device__tags")
    )
    drifted_ids = list(drifted.values_list("device_id", flat=True))
    total = len(drifted_ids)
    viewable = (
        scope("device", Device.objects.filter(tenant=tenant)) if scope is not None else None
    )
    if viewable is not None:
        drifted = drifted.filter(device__in=viewable)
    rows = [
        {
            "rule_id": CONFIG_DRIFT_RULE_ID,
            "rule_name": "Config drift",
            "severity": "warning",
            "object_type": "device",
            "object_type_label": OBJECT_TYPES.get("device", "Devices"),
            "object_route": "/devices",
            "object_id": str(s.device_id),
            "object_repr": (s.device.name or str(s.device_id))[:120],
            "detail": "",
            "site_id": str(s.device.site_id) if s.device.site_id else None,
            "site_name": str(s.device.site) if s.device.site_id else "",
            "tags": sorted(t.slug for t in s.device.tags.all()),
            # Drift is the runner's to clear, not triage's: always open.
            "state": "open",
            "acknowledged_at": None,
            "acknowledged_by": "",
            "acknowledged_until": None,
            "snoozed_until": None,
            "note": "",
        }
        for s in drifted
    ]
    if not total:
        return
    failing = result.get("failing_objects")
    if failing is not None:
        for i in drifted_ids:
            failing.setdefault(("device", str(i)), []).append(("Config drift", "warning", True))
    for s in drifted:
        for t in s.device.tags.all():
            result.setdefault("tags", {}).setdefault(
                t.slug, {"id": t.pk, "name": t.name, "color": t.color,
                 "text_color": t.text_color}
            )
    result["violations"].extend(rows)
    # Counted whole, like a rule's count; the rows are the caller's own.
    result["rules"].append(
        {
            "id": CONFIG_DRIFT_RULE_ID,
            "name": "Config drift",
            "object_type": "device",
            "object_types": ["device"],
            "object_type_label": OBJECT_TYPES["device"],
            "severity": "warning",
            "violations": total,
            "open": total,
            "acknowledged": 0,
            "snoozed": 0,
            "by_type": {"device": total},
            "error": None,
            "not_checked": None,
            "judged": None,
            "unknown": 0,
            "checked_at": None,
        }
    )
    result["total_violations"] = result.get("total_violations", 0) + total


@extend_schema(
    summary="Object types and their simple fields, for the rule form",
    tags=["compliance"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="An object_types list of {value, label} entries.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def compliance_object_types(request):
    """The object types + their available simple fields, for the rule form."""
    return Response(
        {"object_types": [{"value": k, "label": v} for k, v in OBJECT_TYPES.items()]}
    )


@extend_schema(
    summary="The fields a rule's scope and conditions can name",
    tags=["compliance"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="object_types",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated object types (device,virtualmachine,…).",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="fields: [{key, label, kind, types, ops, ref, choices}], and "
                    "config_needs: what the caller lacks to write a configuration check for "
                    "these types, or empty.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def compliance_fields(request):
    """The fields of the chosen types, for the rule builder: each with the
    types that have it, the operators its kind takes, the catalog its values
    come from and its choices. Names and shapes only - never a row's data."""
    from .fields import Registry, payload

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    if not rbac.has_action(request.user, tenant, "compliancerule", "view"):
        return Response({"detail": "compliancerule.view required."}, status=403)
    types = [t for t in (request.query_params.get("object_types") or "").split(",") if t]
    bad = [t for t in types if t not in OBJECT_TYPES]
    if bad or len(set(types)) != len(types):
        return Response({"object_types": f"Pick from: {', '.join(OBJECT_TYPES)}."}, status=400)
    if not types:
        types = list(OBJECT_TYPES)
    # What a host has is offered to who may see it there.
    return Response({"config_needs": "" if _reads_configs(request.user, tenant, types)
                     else _needs_config(types), "fields": [
        f for f in payload(Registry(tenant), types)
        if f["kind"] != "has" or offered(f["key"], lambda slug: rbac.has_action(
            request.user, tenant, slug, "view"), f["types"])]})


@extend_schema(
    summary="What is on the hosts now, for a condition on a name or a version",
    tags=["compliance"], request=OpenApiTypes.OBJECT,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="results: [{value, hosts}], most first, over the hosts you may view."),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def compliance_installed(request):
    """``{object_types, field, match, search?}``: the names that contain ``search``, or
    without it the versions of what ``match`` names. ``field`` is ``package``,
    ``software``, ``service``, ``port``, ``windows_role``, ``antivirus``, ``dotnet`` or
    ``interface``."""
    from .engine import _models

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    data = request.data if isinstance(request.data, dict) else {}
    subject = SUBJECTS.get(str(data.get("field")))
    asked = [t for t in ("device", "virtualmachine") if t in (data.get("object_types") or ())]
    if subject is None or not offered(subject.key, lambda slug: rbac.has_action(
            request.user, tenant, slug, "view"), asked):
        return Response({"results": []})
    search, given = data.get("search"), data.get("match")
    given = {k: v for k, v in given.items() if k != "version"} if isinstance(given, dict) else {}
    match, problem = subject.clean(given)
    if search is not None:
        search, match = str(search)[:128], match or {}
    elif problem or subject.key in ("service", "interface") or not subject.version:
        return Response({"results": []})
    hosts = {t: rbac.restrict_queryset(_models()[t].objects.filter(tenant=tenant),
                                       request.user, tenant, t, "view")
             for t in asked}
    return Response({"results": there(tenant, hosts, subject.key, match, search)})



# ─── Summary (the Overview tab) ──────────────────────────────────────────────

_SEVERITY_RANK = {"critical": 3, "warning": 2, "info": 1}
_TOP_OFFENDERS = 10
#: How many equally bad objects are read to order them by name.
_OFFENDER_TIES = 500


def _empty_bucket() -> dict:
    return {"rules": 0, "failing_rules": 0, "violations": 0, "open": 0}


def _top_offenders(tenant, failing_objects: dict, scope) -> list[dict]:
    """The objects failing the most rules, among those the caller may view.
    Only the ones that can make the list are loaded."""
    from .engine import _models, _site_of

    models = _models()
    visible: dict[str, set | None] = {}
    for object_type in {t for t, _oid in failing_objects}:
        viewable = scope(object_type, models[object_type].objects.filter(tenant=tenant))
        visible[object_type] = None if viewable is None else {
            str(pk) for pk in viewable.order_by().values_list("pk", flat=True)}

    def rank(failures):
        return (-len(failures), -max(_SEVERITY_RANK.get(sev, 0) for _n, sev, _o in failures))

    ranked = sorted(
        ((rank(failures), key, failures) for key, failures in failing_objects.items()
         if visible[key[0]] is None or key[1] in visible[key[0]]),
        key=lambda r: r[0],
    )
    # Ties are settled by name, which takes the row: enough of them to fill
    # the list however the last place is shared.
    last = ranked[_TOP_OFFENDERS - 1][0] if len(ranked) >= _TOP_OFFENDERS else None
    picked = [r for r in ranked if last is None or r[0] <= last][:_OFFENDER_TIES]
    out = []
    for object_type in {key[0] for _r, key, _f in picked}:
        model = models[object_type]
        qs = model.objects.filter(
            tenant=tenant, pk__in=[key[1] for _r, key, _f in picked if key[0] == object_type])
        if object_type != "site" and any(f.name == "site" for f in model._meta.get_fields()):
            qs = qs.select_related("site")
        found = {str(o.pk): o for o in qs}
        for order, (_t, oid), failures in (r for r in picked if r[1][0] == object_type):
            obj = found.get(oid)
            if obj is None:
                continue
            worst = max((sev for _n, sev, _o in failures),
                        key=lambda s: _SEVERITY_RANK.get(s, 0))
            out.append((order, str(obj).lower(), {
                "object_type": object_type,
                "object_type_label": OBJECT_TYPES.get(object_type, object_type),
                "object_id": oid,
                "object_repr": str(obj)[:120],
                "site_name": _site_of(object_type, obj)[1],
                "violations": len(failures),
                "open": sum(1 for _n, _s, is_open in failures if is_open),
                "worst_severity": worst,
                "rules": [name for name, _s, _o in failures],
            }))
    out.sort(key=lambda r: r[:2])
    return [row for _order, _name, row in out[:_TOP_OFFENDERS]]


@extend_schema(
    summary="Compliance overview: totals, per-rule results and top offenders",
    tags=["compliance"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "evaluated_at, totals, by_severity, rules (one row per enabled "
            "rule, worst first) and top_offenders."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def compliance_summary(request):
    """Everything the Overview tab draws, from one evaluation.

    One query reads every rule, one the triage rows, and one scan runs per
    object type the single-field and computed checks cover; a condition rule
    adds one query per type. No violating row is loaded but the top
    offenders', which name only objects the caller may view. Counts are
    whole, like the evaluate endpoint's."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    if not rbac.has_action(request.user, tenant, "compliancerule", "view"):
        return Response({"detail": "compliancerule.view required."}, status=403)

    all_rules = list(ComplianceRule.objects.filter(tenant=tenant))
    enabled = [r for r in all_rules if r.enabled]
    by_id = {str(r.id): r for r in enabled}
    scope = _view_scope(request, tenant)
    result = evaluate(tenant, rules=enabled, list_cap=0)
    _append_config_drift(result, tenant, scope)

    refs = refs_for(enabled, tenant, request.user) if enabled else {}
    rows = []
    for row in result["rules"]:
        rule = by_id.get(row["id"])
        if rule is not None:
            rows.append({**row, **_check_fields(rule, refs)})
        else:
            rows.append({
                **row, "check_type": "", "field": "", "pattern": "", "tag": "",
                "cf_key": "", "eol_fail_on": "", "coverage_fail_on": "",
                "fail_on_unknown": False, "vuln_fail_on": "", "cvss_min": None,
                "vuln_version_only": False, "min_count": None, "uplink_roles": [], "count_members": False,
                "scope": None, "condition": None, "refs": {},
                **{name: False if name == "config_regex" else ""
                   for name in CONFIG_FIELDS},
            })
    # Worst first: open failures by severity, then by how many, then name.
    rows.sort(key=lambda r: (
        -_SEVERITY_RANK.get(r["severity"], 0) if r["open"] else 0,
        -r["open"], -r["violations"], r["name"].lower(),
    ))

    by_severity = {s: _empty_bucket() for s in _SEVERITY_RANK}
    for r in rows:
        b = by_severity.setdefault(r["severity"], _empty_bucket())
        b["rules"] += 1
        b["failing_rules"] += 1 if r["violations"] else 0
        b["violations"] += r["violations"]
        b["open"] += r["open"]

    failing = sum(1 for r in rows if r["violations"])
    not_checked = sum(1 for r in rows if r["not_checked"])
    broken = sum(1 for r in rows if r["error"])
    # Nothing fails, but some objects could not be decided: not a pass.
    unknown = sum(1 for r in rows if r["unknown"] and not r["violations"])
    return Response({
        "evaluated_at": result["evaluated_at"],
        "totals": {
            "rules": len(rows),
            "disabled_rules": len(all_rules) - len(enabled),
            "passing": len(rows) - failing - not_checked - broken - unknown,
            "failing": failing,
            "not_checked": not_checked,
            "broken": broken,
            "unknown": unknown,
            "violations": result["total_violations"],
            "open": sum(r["open"] for r in rows),
            "acknowledged": sum(r["acknowledged"] for r in rows),
            "snoozed": sum(r["snoozed"] for r in rows),
            "objects_in_violation": len(result["failing_objects"]),
        },
        "by_severity": by_severity,
        "rules": rows,
        "top_offenders": _top_offenders(tenant, result["failing_objects"], scope),
        "run": state_of(tenant),
    })


@extend_schema(
    methods=["GET"],
    summary="Where the background run of the connection checks stands",
    tags=["compliance"], request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="run: {status, finished_at, error}, or null without such a rule."),
)
@extend_schema(
    methods=["POST"],
    summary="Run the connection checks now",
    tags=["compliance"], request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description="run, as GET"),
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def compliance_run(request):
    """The run that works out uplink, power and single-point-of-failure
    rules. ``POST`` asks for one; while one is under way another follows it.
    It changes no data of the tenant's, so *view* on compliance rules is
    enough, as it is to evaluate the other rules."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    if not rbac.has_action(request.user, tenant, "compliancerule", "view"):
        return Response({"detail": "compliancerule.view required."}, status=403)
    if request.method == "POST":
        request_run(tenant.pk)
        config_rules.try_again(tenant.pk)
    return Response({"run": state_of(tenant)})


# ─── Triage: acknowledge / snooze ────────────────────────────────────────────

_TRIAGE_MAX_ITEMS = 1000
_SNOOZE_MAX_DAYS = 366
_ACKNOWLEDGE_MAX_DAYS = 366 * 5


class _TriageItemSerializer(serializers.Serializer):
    rule_id = serializers.UUIDField()
    object_id = serializers.UUIDField()


class ComplianceTriageSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["acknowledge", "snooze", "clear"])
    items = _TriageItemSerializer(many=True, allow_empty=False)
    until = serializers.DateTimeField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=255)

    def validate_items(self, value):
        if len(value) > _TRIAGE_MAX_ITEMS:
            raise serializers.ValidationError(
                f"At most {_TRIAGE_MAX_ITEMS} violations at a time."
            )
        return value

    def validate(self, attrs):
        from datetime import timedelta

        from django.utils import timezone

        until = attrs.get("until")
        now = timezone.now()
        if attrs["action"] == "snooze" and until is None:
            raise serializers.ValidationError({"until": "Pick when the snooze ends."})
        if attrs["action"] == "clear" or until is None:
            return attrs
        if until <= now:
            raise serializers.ValidationError({"until": "Pick a time in the future."})
        if attrs["action"] == "snooze" and until > now + timedelta(days=_SNOOZE_MAX_DAYS):
            raise serializers.ValidationError(
                {"until": f"A snooze lasts at most {_SNOOZE_MAX_DAYS} days."}
            )
        if until > now + timedelta(days=_ACKNOWLEDGE_MAX_DAYS):
            raise serializers.ValidationError(
                {"until": "An acknowledgement ends within 5 years, or has no end date."}
            )
        return attrs


_TRIAGE_VERB = {"acknowledge": "Acknowledged", "snooze": "Snoozed", "clear": "Cleared"}


@extend_schema(
    summary="Acknowledge, snooze or clear compliance violations",
    tags=["compliance"],
    request=ComplianceTriageSerializer,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT, description="{updated: n}",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def compliance_triage(request):
    """Record an operator's decision on violations (rule + object pairs).

    ``acknowledge`` marks them seen, for good or until ``until``; ``snooze`` takes them out of the open
    count until ``until``, and ``clear`` returns them to open. Needs
    ``compliancetriage.change`` - its own grant, apart from editing rules;
    each rule must be the tenant's and each object one the caller may view. Every row is written through the model, so the
    change log records it, and each rule and object gets a journal note."""
    from django.db import transaction
    from django.utils import timezone

    from audit.models import JournalEntry, JournalKind
    from audit.site_capture import entry_site_id

    from .models import ComplianceTriage

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    if not rbac.has_action(request.user, tenant, "compliancetriage", "change"):
        return Response({"detail": "compliancetriage.change required."}, status=403)
    ser = ComplianceTriageSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    action = ser.validated_data["action"]
    note = ser.validated_data.get("note", "")
    until = ser.validated_data.get("until")
    items = {(str(i["rule_id"]), str(i["object_id"])) for i in ser.validated_data["items"]}
    rule_ids = {rid for rid, _ in items}

    rules = {
        str(r.id): r
        for r in ComplianceRule.objects.filter(tenant=tenant, pk__in=rule_ids)
    }
    if len(rules) != len(rule_ids):
        raise serializers.ValidationError({"items": "Unknown rule."})

    # Each object must be the tenant's, of one of its rule's types, and one
    # the caller may view - looked for per object type, one query each, before
    # anything is written. Object ids are unique across the tables, so an id
    # names one object whichever type finds it.
    registry = _type_registry()
    objects = {}
    found_type: dict[str, str] = {}
    wanted: dict[str, set[str]] = {}
    for rid, oid in items:
        for object_type in rules[rid].types:
            if object_type in registry:
                wanted.setdefault(object_type, set()).add(oid)
    for object_type, ids in wanted.items():
        model = registry[object_type][0]
        qs = rbac.restrict_queryset(
            model.objects.filter(tenant=tenant, pk__in=ids),
            request.user, tenant, model._meta.model_name, "view",
        )
        for o in qs:
            objects[str(o.pk)] = o
            found_type[str(o.pk)] = object_type
    for rid, oid in items:
        if found_type.get(oid) not in rules[rid].types:
            raise serializers.ValidationError({"items": "Unknown object."})

    user = request.user
    now = timezone.now()
    existing = {
        (str(t.rule_id), str(t.object_id)): t
        for t in ComplianceTriage.objects.filter(
            tenant=tenant, rule_id__in=rule_ids,
            object_id__in={oid for _, oid in items},
        ).select_related("rule")
    }
    verb = _TRIAGE_VERB[action]
    suffix = f" until {until:%Y-%m-%d %H:%M} UTC" if until and action != "clear" else ""
    journal = []
    per_rule: dict[str, list[str]] = {}
    with transaction.atomic():
        for rid, oid in sorted(items):
            rule, obj = rules[rid], objects[oid]
            row = existing.get((rid, oid))
            if action == "clear":
                if row is None:
                    continue
                row.delete()
            else:
                if row is None:
                    row = ComplianceTriage(
                        tenant=tenant, rule=rule, object_type=found_type[oid],
                        object_id=obj.pk,
                    )
                row.object_repr = str(obj)[:120]
                if action == "acknowledge":
                    row.acknowledged_at = now
                    row.acknowledged_by = user
                    row.acknowledged_until = until
                else:
                    row.snoozed_until = until
                    row.snoozed_by = user
                if note:
                    row.note = note
                row.save()
            per_rule.setdefault(rid, []).append(str(obj)[:120])
            text = f"{verb} compliance violation of {rule.name}{suffix}."
            journal.append(JournalEntry(
                tenant=tenant, created_by=user, author_name=user.get_username(),
                object_type=obj._meta.label_lower, object_id=str(obj.pk),
                object_site_id=entry_site_id(obj), kind=JournalKind.INFO,
                comments=f"{text} {note}".strip(),
            ))
        for rid, names in per_rule.items():
            shown = ", ".join(names[:20])
            if len(names) > 20:
                shown += f" and {len(names) - 20} more"
            plural = "s" if len(names) != 1 else ""
            journal.append(JournalEntry(
                tenant=tenant, created_by=user, author_name=user.get_username(),
                object_type="compliance.compliancerule", object_id=rid,
                kind=JournalKind.INFO,
                comments=f"{verb} {len(names)} violation{plural}{suffix}: {shown}. "
                         f"{note}".strip(),
            ))
        JournalEntry.objects.bulk_create(journal)
    return Response({"updated": sum(len(n) for n in per_rule.values())})


# ─── Rule packs (#580) ───────────────────────────────────────────────────────


class CompliancePackApplySerializer(serializers.Serializer):
    add = serializers.ListField(
        child=serializers.CharField(max_length=48), required=False, max_length=200,
        help_text="Keys of the pack's rules to add.",
    )
    update = serializers.BooleanField(
        required=False, default=False,
        help_text="Take the pack's changes on the rules already added.",
    )


def _pack_payload(entry) -> dict:
    """One rule of a pack as the tenant has it, no counts."""
    from .packs import UNITS

    spec, update = entry.spec, entry.update
    label = {key: text for key, text, _fields in UNITS}
    return {
        "key": spec.key,
        "name": spec.name,
        "description": spec.description,
        "severity": spec.severity,
        "object_types": list(spec.types),
        "object_type_label": type_label(spec.types),
        "suggested": spec.suggested,
        "state": entry.state,
        "rule_id": str(entry.rule.id) if entry.rule is not None else None,
        "update": {
            "take": [label[k] for k in update["take"]],
            "keep": [label[k] for k in update["keep"]],
        } if update and (update["take"] or update["keep"]) else None,
    }


@extend_schema(
    summary="Rule packs: ready-made rules and which of them are added",
    tags=["compliance"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="packs: [{key, name, description, rules, added, updates}].",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def compliance_packs(request):
    """The packs Danbyte ships, how many of each one's rules the tenant has,
    and how many have something new: changed in the pack since they were
    added, or new in it."""
    from .packs import PACKS, entries, updates_in

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    if not rbac.has_action(request.user, tenant, "compliancerule", "view"):
        return Response({"detail": "compliancerule.view required."}, status=403)
    out = []
    for pack in PACKS.values():
        found = entries(tenant, pack)
        out.append({
            "key": pack.key, "name": pack.name, "description": pack.description,
            "rules": len(pack.rules),
            "added": sum(1 for e in found if e.rule is not None),
            "updates": updates_in(found),
        })
    return Response({"packs": out})


@extend_schema(
    methods=["GET"],
    summary="One rule pack: its rules, and how many objects each would fail",
    tags=["compliance"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "key, name, description and rules: [{key, name, description, severity, "
            "object_types, state, rule_id, update, in_scope, failing, not_checked, error, "
            "needs, places}]."
        ),
    ),
)
@extend_schema(
    methods=["POST"],
    summary="Add rules from a pack, or take its changes",
    tags=["compliance"],
    request=CompliancePackApplySerializer,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="{added, updated, kept, skipped: [{key, reason}]}",
    ),
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def compliance_pack(request, key):
    """``GET`` tries every rule that is not added yet against what the caller
    may view, like the rule preview, and saves nothing. Needs
    ``compliancerule.add`` or ``change``.

    ``POST {"add": [...], "update": true}`` adds the named rules
    (``compliancerule.add``) and brings the added ones in line with the pack
    (``compliancerule.change``). A part of a rule edited here is kept, and a
    deleted rule comes back only when ``add`` names it."""
    from .packs import PACKS

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant selected."}, status=403)
    may = {a: rbac.has_action(request.user, tenant, "compliancerule", a)
           for a in ("add", "change")}
    if not (may["add"] or may["change"]):
        return Response(
            {"detail": "compliancerule.add or compliancerule.change required."}, status=403)
    pack = PACKS.get(key)
    if pack is None:
        return Response({"detail": "Not found."}, status=404)
    if request.method == "POST":
        return _apply_pack(request, tenant, pack, may)
    return Response(_pack_detail(request, tenant, pack))


#: Past this many cables a pack does not follow them just to open.
_PACK_CABLES = 10_000


def _pack_detail(request, tenant, pack) -> dict:
    from api.models import Cable

    from .engine import preview_rules
    from .packs import CannotAdd, Resolver, entries

    resolver = Resolver(tenant, pack)
    found = entries(tenant, pack, resolver)
    drafts, blocked = {}, {}
    for e in found:
        if e.rule is not None:
            continue
        try:
            drafts[e.spec.key] = ComplianceRule(tenant=tenant, **resolver.values(e.spec))
        except CannotAdd as exc:
            blocked[e.spec.key] = str(exc)

    def universe(object_type, qs):
        return rbac.restrict_queryset(
            qs, request.user, tenant, qs.model._meta.model_name, "view")

    later = {}
    if any(d.check_type in CONNECTION_CHECKS for d in drafts.values()) \
            and Cable.objects.filter(tenant=tenant).count() > _PACK_CABLES:
        later = {d.id: {"in_scope": None, "failing": None, "unknown": None, "error": None,
                        "not_checked": "Counted once it is added"}
                 for d in drafts.values() if d.check_type in CONNECTION_CHECKS}
    tried = later | preview_rules(
        tenant, [d for d in drafts.values() if d.id not in later], universe)
    rows = []
    for e in found:
        draft = drafts.get(e.spec.key)
        rows.append({
            **_pack_payload(e),
            **(tried[draft.id] if draft is not None else {
                "in_scope": None, "failing": None, "unknown": None, "not_checked": None,
                "error": blocked.get(e.spec.key)}),
            # The places of ``places/`` the rule waits for.
            "needs": resolver.open_places(e.spec) if e.rule is None else [],
            "places": [k for k in e.spec.places if pack.place(k).ask],
        })
    return {"key": pack.key, "name": pack.name, "description": pack.description,
            "rules": rows}


def _apply_pack(request, tenant, pack, may) -> Response:
    from django.db import transaction
    from rest_framework.exceptions import PermissionDenied

    from .packs import apply

    ser = CompliancePackApplySerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    add = ser.validated_data.get("add") or []
    update = ser.validated_data["update"]
    for need, wanted in (("add", bool(add)), ("change", update)):
        if wanted and not may[need]:
            return Response({"detail": f"compliancerule.{need} required."}, status=403)
    unknown = [k for k in add if pack.rule(k) is None]
    if unknown:
        raise serializers.ValidationError(
            {"add": f"Not in this pack: {', '.join(unknown[:5])}."})
    with transaction.atomic():
        before = set(ComplianceRule.objects.filter(tenant=tenant, pack=pack.key)
                     .values_list("pk", flat=True))
        result = apply(tenant, pack, add, update)
        # A grant limited to some rules covers what was written too.
        rules = ComplianceRule.objects.filter(tenant=tenant, pack=pack.key)
        for need, qs in (("add", rules.exclude(pk__in=before) if add else None),
                           ("change", rules.filter(pk__in=before) if update else None)):
            if qs is not None and rbac.restrict_queryset(
                qs, request.user, tenant, "compliancerule", need
            ).count() != qs.count():
                raise PermissionDenied("The rules are outside your permission scope.")
    return Response(result)
