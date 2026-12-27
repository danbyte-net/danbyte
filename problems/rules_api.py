"""Rules over the API: who is responsible for what (docs/architecture/problems.md)."""
from __future__ import annotations

import uuid

from django.contrib.auth.models import Group
from django.db import transaction
from django.db.models import Max, Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.bulk_delete import SafeBulkDeleteMixin
from api.models import DeviceRole, DeviceType, Manufacturer, Site
from api.pagination import StandardResultsSetPagination
from api.serializers import (
    ObjectPermsSerializerMixin,
    OwningSiteSerializerMixin,
    TenantScopedModelSerializer,
    TenantScopedPrimaryKeyRelatedField,
)
from api.views import _get_active_tenant
from api.viewsets import CatalogLocalityMixin, TenantScopedViewSet
from audit.bulk import log_field_change
from auth_api import rbac
from core.models import Tag
from oncall.models import OnCallTeam

from . import access, rules, when
from .kinds import KINDS, as_uuid
from .models import ProblemRule, ProblemRulePick, ProblemSettings

MAX_PICKS = 2000
SHOWN = 20


class ViewableTeam(TenantScopedPrimaryKeyRelatedField):
    default_error_messages = {
        "does_not_exist": "This team doesn't exist, or you may not see it.",
    }

    def get_queryset(self):
        from oncall.api import teams_of

        request = self.context.get("request") if self.context else None
        return super().get_queryset() if request is None else teams_of(request)


class GroupsField(serializers.PrimaryKeyRelatedField):
    """Groups of this tenant; those that are chosen already may stay."""

    def get_queryset(self):
        from auth_api.people_api import tenant_groups

        request = self.context.get("request") if self.context else None
        if request is None:
            return Group.objects.all()
        found = tenant_groups(_get_active_tenant(request), request.user)
        held = getattr(self.root, "instance", None)
        if getattr(held, "pk", None) and not held._state.adding:
            return Group.objects.filter(
                Q(pk__in=found.values("pk")) | Q(pk__in=held.visible_groups.values("pk")))
        return found


def _ids(source, model) -> TenantScopedPrimaryKeyRelatedField:
    return TenantScopedPrimaryKeyRelatedField(
        source=source, queryset=model.objects.all(), many=True, required=False, write_only=True)


def named(rows, name="name", *more) -> list[dict]:
    return [{"id": str(o.pk), "name": getattr(o, name), **{k: getattr(o, k) for k in more}}
            for o in sorted(rows.all(), key=lambda o: getattr(o, name).lower())]


def group_list(rows) -> list[dict]:
    return [{"id": g.pk, "name": g.name} for g in sorted(rows.all(), key=lambda g: g.name.lower())]


class PickSerializer(serializers.Serializer):
    object_type = serializers.ChoiceField(choices=[(k.slug, k.label) for k in KINDS.values()])
    object_id = serializers.UUIDField()
    exclude = serializers.BooleanField(default=False)


class RuleSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin,
                     TenantScopedModelSerializer):
    team = serializers.SerializerMethodField()
    team_id = ViewableTeam(source="team", queryset=OnCallTeam.objects.all(), write_only=True,
                           error_messages={"required": "Choose a team.", "null": "Choose a team."})
    object_types = serializers.ListField(
        child=serializers.ChoiceField(choices=[(k.slug, k.label) for k in KINDS.values()]),
        required=False)
    sites = serializers.SerializerMethodField()
    site_ids = _ids("sites", Site)
    roles = serializers.SerializerMethodField()
    role_ids = _ids("roles", DeviceRole)
    device_types = serializers.SerializerMethodField()
    device_type_ids = _ids("device_types", DeviceType)
    manufacturers = serializers.SerializerMethodField()
    manufacturer_ids = _ids("manufacturers", Manufacturer)
    tags = serializers.SerializerMethodField()
    tag_ids = _ids("tags", Tag)
    visible_groups = serializers.SerializerMethodField()
    visible_group_ids = GroupsField(
        source="visible_groups", queryset=Group.objects.all(), many=True, required=False,
        write_only=True)
    picks = serializers.SerializerMethodField()
    problem = serializers.SerializerMethodField(
        help_text="Why reports would reach nobody: team_empty, mail_off, limit_gone (all of what "
                  "a field was set to has been deleted), or never_open (the hours of the rule and "
                  "of the team never meet). Empty: they arrive.")

    #: The lists the change log doesn't see by itself.
    LISTS = {"sites": "sites", "roles": "device roles", "device_types": "device types",
             "manufacturers": "manufacturers", "tags": "tags", "visible_groups": "groups"}

    class Meta:
        model = ProblemRule
        fields = [
            "id", "name", "enabled", "position", "team", "team_id", "object_types",
            "sites", "site_ids", "roles", "role_ids", "device_types", "device_type_ids",
            "manufacturers", "manufacturer_ids", "tags", "tag_ids", "picks", "text", "night",
            "hours", "visible", "visible_groups", "visible_group_ids", "owning_site",
            "owning_site_id", "problem", "permissions", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "position", "created_at", "updated_at"]
        # validate_name() answers for the name, whatever its case.
        validators = []

    # ── reading ──

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_team(self, obj):
        return {"id": str(obj.team_id), "name": obj.team.name, "color": obj.team.color}

    def get_sites(self, obj) -> list[dict]:
        return named(obj.sites)

    def get_roles(self, obj) -> list[dict]:
        return named(obj.roles, "name", "color")

    def get_device_types(self, obj) -> list[dict]:
        return named(obj.device_types, "model")

    def get_manufacturers(self, obj) -> list[dict]:
        return named(obj.manufacturers)

    def get_tags(self, obj) -> list[dict]:
        return named(obj.tags, "name", "color")

    def get_visible_groups(self, obj) -> list[dict]:
        return group_list(obj.visible_groups)

    def _page(self, obj) -> list:
        page = getattr(self.parent, "instance", None)
        return page if isinstance(page, list) and obj in page else [obj]

    def get_picks(self, obj) -> list[dict]:
        """Those of the objects the reader may view; the others stay as they
        are when the rule is saved."""
        known = self.context.setdefault("problem_picks", {})
        if obj.pk not in known:
            page = self._page(obj)
            known.update(read_picks(self.context.get("request"), page))
        return known[obj.pk]

    def get_problem(self, obj) -> str:
        known = self.context.setdefault("problem_rules", {})
        if obj.pk not in known:
            page = {r.pk for r in self._page(obj)}
            known.update(when.rule_problems(obj.tenant, [
                r for r in rules.load(obj.tenant, enabled=False) if r.pk in page]))
        return known.get(obj.pk, "")

    # ── writing ──

    def validate_name(self, value):
        value = value.strip()
        others = ProblemRule.objects.filter(
            name__iexact=value, tenant=_get_active_tenant(self.context["request"]))
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError("There is already a rule with this name.")
        return value

    def validate_object_types(self, value):
        return [slug for slug in KINDS if slug in value]

    def validate_hours(self, value):
        from api.business_hours import ScheduleError, validate_schedule

        try:
            return validate_schedule(value)
        except ScheduleError as err:
            raise serializers.ValidationError(str(err)) from err

    def _picks_in(self) -> dict | None:
        """``{(kind, id): exclude}`` as sent, or None when it wasn't."""
        if "picks" not in self.initial_data:
            return None
        said = PickSerializer(data=self.initial_data["picks"] or [], many=True)
        if not said.is_valid():
            raise serializers.ValidationError({"picks": said.errors})
        wanted = {(p["object_type"], p["object_id"]): p["exclude"] for p in said.validated_data}
        if len(wanted) > MAX_PICKS:
            raise serializers.ValidationError({"picks": f"At most {MAX_PICKS} objects."})
        if set(wanted) - seen_picks(self.context["request"], wanted):
            raise serializers.ValidationError(
                {"picks": "One of these objects doesn't exist, or you may not see it."})
        return wanted

    def validate(self, attrs):
        attrs = super().validate(attrs)
        picks = self._picks_in()
        types = attrs.get("object_types", self.instance.object_types if self.instance else [])
        if picks is not None:
            by_hand = not all(picks.values())
        else:
            by_hand = self.instance is not None and self.instance.picks.filter(
                exclude=False).exists()
        if not types and not by_hand and not self._holds_hidden():
            raise serializers.ValidationError(
                {"object_types": "Choose what the rule is about, or pick objects."})
        self._new_picks = picks
        return attrs

    def _holds_hidden(self) -> bool:
        if self.instance is None:
            return False
        held = {(t, i) for t, i in self.instance.picks.filter(exclude=False).values_list(
            "object_type", "object_id")}
        return bool(held - seen_picks(self.context["request"], held))

    def _lists(self, rule) -> dict:
        out = {name: ", ".join(str(getattr(o, "model", None) or o.name) for o in
                               getattr(rule, name).all()) for name in self.LISTS}
        picks = list(rule.picks.values_list("object_type", "object_id", "exclude"))
        for said, exclude in (("picked by hand", False), ("exceptions", True)):
            n = sum(1 for p in picks if p[2] is exclude)
            out[said] = f"{n} object{'' if n == 1 else 's'}" if n else ""
        return out

    def _save(self, save, before) -> ProblemRule:
        with transaction.atomic():
            rule = save()
            if self._new_picks is not None:
                held = {(t, i) for t, i in rule.picks.values_list("object_type", "object_id")}
                hidden = held - seen_picks(self.context["request"], held)
                rule.picks.exclude(pk__in=[
                    p.pk for p in rule.picks.all() if (p.object_type, p.object_id) in hidden]
                ).delete()
                ProblemRulePick.objects.bulk_create([
                    ProblemRulePick(rule=rule, object_type=t, object_id=i, exclude=x)
                    for (t, i), x in self._new_picks.items()])
            getattr(rule, "_prefetched_objects_cache", {}).clear()
            limits = [name for name in rules.LIMITS if getattr(rule, name).exists()
                      or (name in rule.limits and name not in self.validated_data)]
            if limits != rule.limits:
                rule.limits = limits
                ProblemRule.objects.filter(pk=rule.pk).update(limits=limits)
            for name, now in self._lists(rule).items():
                log_field_change(rule, self.LISTS.get(name, name), before.get(name) or None,
                                 now or None)
        return rule

    def create(self, validated):
        last = ProblemRule.objects.filter(tenant=validated["tenant"]).aggregate(
            last=Max("position"))["last"]
        validated["position"] = 0 if last is None else last + 1
        if when.team_hours(validated["team"]):
            # Those of the team count anyway, and the default ones may never meet them.
            validated.setdefault("hours", {})
        return self._save(lambda: super(RuleSerializer, self).create(validated), {})

    def update(self, instance, validated):
        before = self._lists(instance)
        return self._save(lambda: super(RuleSerializer, self).update(instance, validated), before)


def seen_picks(request, picks) -> set:
    """Of ``(kind, id)``, those of objects the caller may view. One query a kind."""
    tenant, by_kind = _get_active_tenant(request), {}
    for slug, pk in picks:
        by_kind.setdefault(slug, set()).add(pk)
    return {(slug, pk) for slug, ids in by_kind.items() if slug in KINDS
            for pk in KINDS[slug].seen(request.user, tenant).filter(pk__in=ids).values_list(
                "pk", flat=True)}


def read_picks(request, page) -> dict:
    from .kinds import live_names

    rows = list(ProblemRulePick.objects.filter(rule__in=[r.pk for r in page]))
    keys = {(p.object_type, p.object_id) for p in rows}
    if request is not None:
        keys = seen_picks(request, keys)
    names, out = live_names(keys), {r.pk: [] for r in page}
    for p in rows:
        key = (p.object_type, p.object_id)
        if key in names:
            out[p.rule_id].append({"object_type": p.object_type, "object_id": str(p.object_id),
                                   "name": names[key], "exclude": p.exclude})
    for picks in out.values():
        picks.sort(key=lambda p: (p["exclude"], p["object_type"], p["name"].lower()))
    return out


class PreviewSerializer(RuleSerializer):
    """A form that isn't finished."""

    name = serializers.CharField(required=False, allow_blank=True)
    team_id = ViewableTeam(source="team", queryset=OnCallTeam.objects.all(), write_only=True,
                           required=False, allow_null=True)

    def validate_name(self, value):
        return value

    def _holds_hidden(self) -> bool:
        return True  # nothing chosen yet is no mistake here


class RuleViewSet(CatalogLocalityMixin, SafeBulkDeleteMixin, TenantScopedViewSet):
    """Who is responsible for which objects. The first rule that matches counts;
    an object picked by hand goes before all matching."""

    queryset = ProblemRule.objects.select_related("tenant", "team").prefetch_related(
        "sites", "roles", "device_types", "manufacturers", "tags", "visible_groups").order_by(
        "position", "created_at")
    serializer_class = RuleSerializer
    rbac_action_map = {"bulk_delete": "delete", "order": "change", "preview": "view"}

    def get_queryset(self):
        rows = super().get_queryset()
        params = self.request.query_params if self.request else {}
        if raw := params.get("team"):
            rows = rows.filter(team=as_uuid(raw))
        if search := params.get("search", "").strip():
            rows = rows.filter(Q(name__icontains=search) | Q(team__name__icontains=search))
        return rows

    @extend_schema(summary="Put rules in another order", request=OpenApiTypes.OBJECT,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"])
    def order(self, request):
        """``{"ids": [...]}`` in the wanted order. They change places among
        themselves; rules that aren't named stay where they are."""
        tenant, ids = self._tenant_or_403(), request.data.get("ids")
        wanted = [as_uuid(i) for i in ids] if isinstance(ids, list) else []
        if not wanted or None in wanted or len(set(wanted)) != len(wanted):
            raise ValidationError({"ids": "Give the ids of the rules, each once."})
        may = set(rbac.restrict_queryset(
            ProblemRule.objects.filter(tenant=tenant), request.user, tenant, "problemrule",
            "change").filter(pk__in=wanted).values_list("pk", flat=True))
        if may != set(wanted):
            raise PermissionDenied("You may not change one of these rules.")
        with transaction.atomic():
            rows = list(ProblemRule.objects.select_for_update().filter(tenant=tenant).order_by(
                "position", "created_at", "pk"))
            named, turn = {r.pk: r for r in rows}, iter(wanted)
            if not set(wanted) <= set(named):
                raise ValidationError({"ids": "One of these rules was deleted. Load them again."})
            after = [named[next(turn)] if r.pk in may else r for r in rows]
            for position, rule in enumerate(after):
                if rule.position != position:
                    rule.position = position
                    rule.save(update_fields=["position", "updated_at"])
        return Response({"ids": [str(r.pk) for r in after]})

    @extend_schema(summary="What a rule would match", request=RuleSerializer,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"])
    def preview(self, request):
        """Of the objects the caller may view. ``taken_by_earlier``: match, but
        belong to another rule. ``id``: the rule that is being edited."""
        tenant = self._tenant_or_403()
        pk = as_uuid(request.data.get("id"))
        said = PreviewSerializer(data=request.data, context=self.get_serializer_context())
        said.is_valid(raise_exception=True)
        return Response(_preview(request, tenant, pk, said.validated_data, said._new_picks or {}))


def _preview(request, tenant, pk, data, picks) -> dict:
    row = ProblemRule(
        pk=pk or uuid.uuid4(), tenant=tenant, object_types=data.get("object_types", []),
        owning_site=data.get("owning_site"))
    by_kind = {False: {}, True: {}}
    for (slug, object_id), exclude in picks.items():
        by_kind[exclude].setdefault(slug, []).append(object_id)
    mine = rules.Rule(row, {name: [o.pk for o in data.get(name, [])] for name in rules.LIMITS},
                      by_kind[False], by_kind[True])
    others = rules.load(tenant)
    place = next((n for n, r in enumerate(others) if r.pk == pk), len(others))
    others = [r for r in others if r.pk != pk]
    others.insert(place, mine)
    counts, first, won = {}, [], 0
    for kind in KINDS.values():
        reach = mine.reaches(kind)
        if reach is None:
            continue
        rows = kind.seen(request.user, tenant).filter(reach).order_by()
        if n := rows.count():
            counts[kind.slug] = n
            won += rules.with_rule(rows, kind, others).filter(**{rules.RULE: mine.pk}).count()
            if len(first) < SHOWN:
                first += [{"object_type": kind.slug, "id": str(i), "name": name} for i, name in
                          rows.order_by(kind.name, "pk").values_list("pk", kind.name)[
                              :SHOWN - len(first)]]
    total = sum(counts.values())
    return {"count": total, "by_type": counts, "first": first, "taken_by_earlier": total - won}


# ─── what no rule covers ─────────────────────────────────────────────────────

class _Chain:
    """Several querysets after each other, cut into pages without reading them."""

    ordered = True

    def __init__(self, parts, counts):
        self.parts, self.counts = parts, counts

    def count(self) -> int:
        return sum(self.counts)

    def __len__(self) -> int:
        return self.count()

    def __getitem__(self, cut) -> list:
        start, stop, out = cut.start or 0, cut.stop, []
        for (kind, rows), n in zip(self.parts, self.counts, strict=True):
            if start < n and stop > 0:
                out += [(kind, obj) for obj in rows[max(start, 0):min(stop, n)]]
            start, stop = start - n, stop - n
        return out


@extend_schema(
    summary="Objects nobody is responsible for", tags=["problems"], responses=OpenApiTypes.OBJECT,
    parameters=[OpenApiParameter("object_type", OpenApiTypes.STR, enum=list(KINDS))])
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def uncovered(request):
    """Of those the caller may view. Takes the right to view rules."""
    tenant = _get_active_tenant(request)
    if tenant is None or not rbac.has_action(request.user, tenant, "problemrule", "view"):
        raise PermissionDenied()
    wanted, search = request.query_params.get("object_type"), request.query_params.get("search")
    if wanted and wanted not in KINDS:
        raise ValidationError({"object_type": f"One of {', '.join(KINDS)}."})
    loaded, parts, counts = rules.load(tenant), [], {}
    for kind in KINDS.values():
        rows = rules.with_rule(kind.seen(request.user, tenant), kind, loaded).filter(
            **{f"{rules.RULE}__isnull": True}).order_by(kind.name, "pk")
        if search:
            rows = rows.filter(**{f"{kind.name}__icontains": search.strip()})
        counts[kind.slug] = rows.order_by().count()
        if not wanted or wanted == kind.slug:
            if "site" in {f.name for f in kind.model._meta.fields}:
                rows = rows.select_related("site")
            parts.append((kind, rows))
    pages = StandardResultsSetPagination()
    page = pages.paginate_queryset(
        _Chain(parts, [counts[kind.slug] for kind, _rows in parts]), request)
    sites = rbac.ViewableRows(request.user, tenant)
    sites.prime("site", {getattr(o, "site_id", None) for _kind, o in page})

    def row(kind, obj):
        site = getattr(obj, "site", None)
        return {"object_type": kind.slug, "id": str(obj.pk), "name": getattr(obj, kind.name),
                "site": {"id": str(site.pk), "name": site.name}
                if site is not None and sites.may_view("site", site.pk) else None}

    out = pages.get_paginated_response([row(*r) for r in page])
    out.data["counts"] = counts
    return out


# ─── the settings ────────────────────────────────────────────────────────────

class SettingsSerializer(serializers.ModelSerializer):
    visible_groups = serializers.SerializerMethodField()
    visible_group_ids = GroupsField(
        source="visible_groups", queryset=Group.objects.all(), many=True, required=False,
        write_only=True)
    keep_closed_months = serializers.IntegerField(
        min_value=1, max_value=600, allow_null=True, required=False)

    class Meta:
        model = ProblemSettings
        fields = ["visible", "visible_groups", "visible_group_ids", "keep_closed_months"]

    def get_visible_groups(self, obj) -> list[dict]:
        return [] if obj._state.adding else group_list(obj.visible_groups)

    def save_for(self, tenant) -> None:
        with transaction.atomic():
            row, _made = ProblemSettings.objects.get_or_create(tenant=tenant)
            before = ", ".join(g["name"] for g in group_list(row.visible_groups))
            self.instance = super().update(row, dict(self.validated_data))
            now = ", ".join(g["name"] for g in group_list(row.visible_groups))
            log_field_change(row, "groups", before, now)


@extend_schema(methods=["GET"], summary="Settings for problems", tags=["problems"],
               responses=SettingsSerializer)
@extend_schema(methods=["PATCH"], summary="Change the settings for problems", tags=["problems"],
               request=SettingsSerializer, responses=SettingsSerializer)
@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def settings(request):
    """For whoever manages the tenant."""
    tenant = _get_active_tenant(request)
    if tenant is None or not access.sees_all(request.user, tenant):
        raise PermissionDenied()
    row = ProblemSettings.of(tenant)
    if request.method == "PATCH":
        said = SettingsSerializer(row, data=request.data, partial=True,
                                  context={"request": request})
        said.is_valid(raise_exception=True)
        said.save_for(tenant)
        row = said.instance
    return Response(SettingsSerializer(row).data)
