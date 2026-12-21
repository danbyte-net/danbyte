"""Blueprints over the API (docs/features/blueprints.md).

* ``/api/blueprints/`` - the catalog: CRUD, ``?search=``, ``?site=`` (the
  blueprints that may deploy at a site: global ones and that site's local ones).
  Global or local to a site like device types (``promote``/``assign-site``).
  The body is checked on save; ``parameters`` and ``summary`` are derived
  from it, and ``version`` goes up when it changes.
* ``POST /api/blueprints/check/ {body}`` - what a body declares, with errors.
* ``POST /api/blueprints/<id>/plan/ {site_id, location_id, values}`` - the
  review: every object as it would be made, errors on the object they
  belong to, and a ``token`` when there are none. Nothing is written.
* ``POST /api/blueprints/<id>/deploy/ {…, token}`` - apply, all or nothing.
  201 with the deployment; 409 with ``reason`` and a fresh ``plan`` when
  anything changed since the review.
* ``POST /api/blueprints/<id>/stage/ {…, token, task, title, planned_for,
  responsible, note}`` - record the reviewed deploy as one planned change
  (:mod:`blueprints.staging`). 201 with the deployment, state ``planned``.
* ``GET /api/blueprints/<id>/drift/`` - which of its applied deployments
  differ from it now (:mod:`blueprints.drift`); on demand, never on a list.
* ``/api/blueprint-deployments/`` - the records, read only, ``?blueprint=``,
  ``?site=``, ``?state=``.
* ``GET …/<id>/removal/?include=`` and ``POST …/<id>/remove/ {token, include}``
  - review and remove what it made (:mod:`blueprints.teardown`); 409 with a
  fresh review when it moved.
* ``GET …/<id>/compare/`` - each object against what the body renders now.
* ``GET …/for-object/?object_type=&object_id=`` - the deployments that made
  or adopted one object.

``deploy`` is its own verb on blueprints; see :func:`blueprints.engine.check_gate`.
"""
from __future__ import annotations

from django.db.models import Count, Q
from django.utils.text import slugify
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    extend_schema_field,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework import status as drf_status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from api.applications_api import _uuid_param
from api.models import Location, Site
from api.natural import natural
from api.serializers import NumIdModelSerializer, OwningSiteSerializerMixin
from api.views import _get_active_tenant
from api.viewsets import (
    CatalogLocalityMixin,
    StandardPagination,
    TenantScopedReadViewSet,
    TenantScopedViewSet,
)

from . import drift, engine, schema, staging, teardown
from .models import Blueprint, BlueprintDeployment, BlueprintDeploymentObject


def _user_ref(user):
    if user is None:
        return None
    full = f"{user.first_name} {user.last_name}".strip()
    return {"id": user.pk, "username": user.username, "name": full or user.username}


class BlueprintSerializer(OwningSiteSerializerMixin, NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True, max_length=128)
    body = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    summary_text = serializers.SerializerMethodField()
    deployment_count = serializers.SerializerMethodField()
    can_deploy = serializers.SerializerMethodField()

    class Meta:
        model = Blueprint
        fields = [
            "id", "numid", "name", "slug", "description", "body", "version",
            "parameters", "summary", "summary_text", "owning_site", "owning_site_id",
            "deployment_count", "can_deploy", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "numid", "version", "parameters", "summary",
                            "created_at", "updated_at"]

    def get_summary_text(self, obj) -> str:
        return schema.summary_text(obj.summary or {})

    def get_deployment_count(self, obj) -> int:
        n = getattr(obj, "deployment_count_annotated", None)
        return n if n is not None else obj.deployments.count()

    def get_can_deploy(self, obj) -> bool:
        """Whether the caller holds ``deploy`` on blueprints at all; the site
        is checked when they pick one."""
        from auth_api import rbac

        request = self.context.get("request")
        if request is None:
            return False
        tenant = _get_active_tenant(request)
        return bool(tenant) and rbac.has_action(request.user, tenant, "blueprint", "deploy")

    def validate_name(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("A name is required.")
        return value

    def validate_body(self, value):
        found = schema.analyse(value)
        if found["errors"]:
            raise serializers.ValidationError(
                [f"{e['where']}: {e['message']}" for e in found["errors"]])
        self._analysed = found
        return value

    def _apply_body(self, validated):
        if "body" not in validated:
            if self.instance is None:
                validated["body"] = ""
                validated["parameters"], validated["summary"] = [], {}
            return
        found = getattr(self, "_analysed", None) or schema.analyse(validated["body"])
        validated["parameters"] = found["parameters"]
        validated["summary"] = found["summary"]
        if self.instance is not None and validated["body"] != self.instance.body:
            validated["version"] = self.instance.version + 1

    def create(self, validated_data):
        self._apply_body(validated_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        self._apply_body(validated_data)
        return super().update(instance, validated_data)


class BlueprintMiniSerializer(NumIdModelSerializer):
    summary_text = serializers.SerializerMethodField()

    class Meta:
        model = Blueprint
        fields = ["id", "numid", "name", "slug", "version", "summary_text"]

    def get_summary_text(self, obj) -> str:
        return schema.summary_text(obj.summary or {})


def _slug_for(serializer, tenant):
    data = serializer.validated_data
    inst = serializer.instance
    name = data.get("name") or (inst.name if inst else "")
    slug = data.get("slug") or (inst.slug if inst else "") or slugify(name)[:128]
    if not slug:
        raise ValidationError({"name": "Give it a name with letters or digits."})
    data["slug"] = slug
    clash = Blueprint.objects.filter(tenant=tenant, slug=slug)
    if inst is not None:
        clash = clash.exclude(pk=inst.pk)
    if clash.exists():
        raise ValidationError({"name": "A blueprint with this name already exists."})


class _TargetSerializer(serializers.Serializer):
    site_id = serializers.UUIDField()
    location_id = serializers.UUIDField(required=False, allow_null=True)
    values = serializers.DictField(required=False)
    token = serializers.CharField(required=False, allow_blank=True)
    #: Values typed in place of the review's picks, by the row's ``where``.
    overrides = serializers.DictField(required=False)
    #: Rows whose clash the person chose to adopt, by ``where``.
    adopt = serializers.ListField(child=serializers.CharField(max_length=200),
                                  required=False, max_length=500)


class _StageSerializer(_TargetSerializer):
    task = serializers.UUIDField(required=False, allow_null=True)
    title = serializers.CharField(required=False, allow_blank=True, max_length=120)
    planned_for = serializers.DateField(required=False, allow_null=True)
    responsible = serializers.IntegerField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=255)


class BlueprintViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    # Review, deploy and check read the blueprint; deploy checks its own verb
    # and every object's add (blueprints.engine.check_gate).
    rbac_action_map = {"plan": "view", "deploy": "view", "check": "view", "stage": "view",
                       "drift": "view"}
    queryset = Blueprint.objects.order_by(natural("name"))
    serializer_class = BlueprintSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return BlueprintMiniSerializer
        return BlueprintSerializer

    @extend_schema(parameters=[
        OpenApiParameter("search", OpenApiTypes.STR, OpenApiParameter.QUERY),
        OpenApiParameter("site", OpenApiTypes.UUID, OpenApiParameter.QUERY),
        OpenApiParameter("picker", OpenApiTypes.STR, OpenApiParameter.QUERY),
    ])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = super().get_queryset().annotate(
            deployment_count_annotated=Count("deployments", distinct=True))
        if not self.request:
            return qs
        params = self.request.query_params
        s = params.get("search", "").strip()
        if s:
            qs = qs.filter(Q(name__icontains=s) | Q(slug__icontains=s)
                           | Q(description__icontains=s))
        site = _uuid_param(params, "site")
        if site:
            qs = qs.filter(Q(owning_site__isnull=True) | Q(owning_site_id=site))
        return qs

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        _slug_for(serializer, tenant)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        _slug_for(serializer, self._tenant_or_403())
        serializer.save()

    def _target(self, request):
        tenant = self._tenant_or_403()
        ser = _TargetSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        site = Site.objects.filter(pk=data["site_id"], tenant=tenant).first()
        if site is None:
            raise ValidationError({"site_id": "Pick a site of this tenant you can see."})
        location = None
        if data.get("location_id"):
            location = Location.objects.filter(pk=data["location_id"], tenant=tenant).first()
            if location is None:
                raise ValidationError({"location_id": f"Pick a location at {site.name}."})
        self._choices = {"overrides": data.get("overrides") or {},
                         "adopt": data.get("adopt") or []}
        return tenant, site, location, data.get("values") or {}, data.get("token") or ""

    @extend_schema(
        summary="What a blueprint body declares",
        request=inline_serializer(name="BlueprintCheckRequest", fields={
            "body": serializers.CharField(allow_blank=True)}),
        responses={200: OpenApiTypes.OBJECT},
    )
    @action(detail=False, methods=["post"], url_path="check")
    def check(self, request):
        """``{parameters, summary, summary_text, errors}`` for a body; nothing
        is saved. The editor calls it as you type."""
        body = (request.data or {}).get("body", "")
        if not isinstance(body, str):
            raise ValidationError({"body": "Text."})
        found = schema.analyse(body)
        found["summary_text"] = schema.summary_text(found["summary"])
        # The shape the code editor's live check reads (TemplateCheck).
        found["ok"] = not found["errors"]
        first = found["errors"][0] if found["errors"] else None
        found["error"] = None if first is None else {
            "message": f"{first['where']}: {first['message']}",
            "line": schema.line_of(body, first),
        }
        return Response(found)

    @extend_schema(summary="Review a deploy", request=_TargetSerializer,
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="plan")
    def plan(self, request, pk=None):
        blueprint = self.get_object()
        tenant, site, location, values, _token = self._target(request)
        result = engine.run(request, tenant, blueprint, site, location, values,
                            **self._choices)
        return Response(result.as_dict())

    @extend_schema(
        summary="Apply a reviewed deploy",
        request=_TargetSerializer,
        responses={201: OpenApiTypes.OBJECT, 409: OpenApiTypes.OBJECT},
    )
    @action(detail=True, methods=["post"], url_path="deploy")
    def deploy(self, request, pk=None):
        blueprint = self.get_object()
        tenant, site, location, values, token = self._target(request)
        try:
            result = engine.run(request, tenant, blueprint, site, location, values,
                                commit=True, token=token, **self._choices)
        except engine.Conflict as conflict:
            return Response(
                {"detail": conflict.reason, "reason": conflict.reason,
                 "plan": conflict.plan.as_dict()},
                status=drf_status.HTTP_409_CONFLICT,
            )
        data = result.as_dict()
        data["deployment"] = BlueprintDeploymentSerializer(
            result.deployment, context=self.get_serializer_context()).data
        return Response(data, status=drf_status.HTTP_201_CREATED)

    @extend_schema(
        summary="Stage a reviewed deploy as a planned change",
        request=_StageSerializer,
        responses={201: OpenApiTypes.OBJECT, 409: OpenApiTypes.OBJECT},
    )
    @action(detail=True, methods=["post"], url_path="stage")
    def stage(self, request, pk=None):
        from planning.serializers import PlannedChangeSerializer

        blueprint = self.get_object()
        tenant, site, location, values, token = self._target(request)
        body = request.data if isinstance(request.data, dict) else {}
        # The planned change's own fields, checked by its own serializer
        # (the task in this tenant, the responsible person a member).
        meta = PlannedChangeSerializer(
            data={"object_type": staging.OBJECT_TYPE, "kind": "create",
                  "payload": {"blueprint": str(blueprint.pk)},
                  **{k: body[k] for k in ("task", "title", "planned_for", "note",
                                          "responsible") if k in body}},
            context=self.get_serializer_context())
        meta.is_valid(raise_exception=True)
        details = {k: meta.validated_data[k] for k in (
            "task", "title", "planned_for", "note", "responsible")
            if k in meta.validated_data}
        task = details.get("task")
        if task is not None:
            from auth_api import rbac
            from planning.models import Task

            if not rbac.restrict_queryset(Task.objects.filter(pk=task.pk, tenant=tenant),
                                          request.user, tenant, "task", "view").exists():
                raise ValidationError({"task": "Task is not in this tenant."})
        try:
            dep, pc = staging.stage(request, tenant, blueprint, site, location, values,
                                    token, details, **self._choices)
        except engine.Conflict as conflict:
            return Response(
                {"detail": conflict.reason, "reason": conflict.reason,
                 "plan": conflict.plan.as_dict()},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return Response({
            "deployment": BlueprintDeploymentSerializer(
                dep, context=self.get_serializer_context()).data,
            "planned_change": {"id": str(pc.pk), "title": pc.title,
                               "task": str(pc.task_id) if pc.task_id else None,
                               "board": str(pc.task.board_id) if pc.task_id else None},
        }, status=drf_status.HTTP_201_CREATED)

    @extend_schema(summary="Which deployments differ from the blueprint now",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="drift")
    def drift(self, request, pk=None):
        """Computed on demand: every applied deployment of it the caller may
        view (the newest 100), compared like its Compare tab."""
        blueprint = self.get_object()
        tenant = self._tenant_or_403()
        deps = BlueprintDeploymentViewSet.visible(request).filter(
            blueprint=blueprint, state=BlueprintDeployment.APPLIED
        ).select_related("site", "location", "blueprint")[:100]
        deps = list(deps)
        differ = drift.differing(request, tenant, deps)
        return Response({"checked": len(deps), "differ": len(differ), "ids": differ})



class BlueprintDeploymentSerializer(NumIdModelSerializer):
    blueprint = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    summary_text = serializers.SerializerMethodField()
    objects = serializers.SerializerMethodField()
    object_count = serializers.SerializerMethodField()
    removed_by = serializers.SerializerMethodField()
    planned_change = serializers.SerializerMethodField()
    can_remove = serializers.SerializerMethodField()

    class Meta:
        model = BlueprintDeployment
        fields = [
            "id", "numid", "blueprint", "blueprint_name", "blueprint_version", "site", "location",
            "values", "summary", "summary_text", "cause", "created_by", "created_at",
            "state", "applied_at", "removed_at", "removed_by", "planned_change", "can_remove",
            "object_count", "objects", "body",
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_blueprint(self, obj):
        d = obj.blueprint
        if d is None:
            return None
        return {"id": str(d.pk), "name": d.name, "version": d.version}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        return {"id": str(obj.site_id), "name": obj.site.name}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        loc = obj.location
        return {"id": str(loc.pk), "name": loc.name} if loc else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_created_by(self, obj):
        return _user_ref(obj.created_by)

    def get_summary_text(self, obj) -> str:
        return schema.summary_text(obj.summary or {})

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_removed_by(self, obj):
        return _user_ref(obj.removed_by)

    def _one(self) -> bool:
        return getattr(self.context.get("view"), "action", None) in (
            "retrieve", "deploy", "stage", "remove")

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_planned_change(self, obj):
        """On one deployment: the planned change it was staged as, if any."""
        if not self._one():
            return None
        pc = staging.planned_change_of(obj)
        if pc is None:
            return None
        return {"id": str(pc.pk), "title": pc.title, "state": pc.state,
                "task": str(pc.task_id) if pc.task_id else None,
                "board": str(pc.task.board_id) if pc.task_id else None}

    def get_can_remove(self, obj) -> bool:
        """Whether the caller passes the deployment's own gate; each
        object's delete is checked by the removal review."""
        if not self._one() or obj.state != BlueprintDeployment.APPLIED:
            return False
        request = self.context.get("request")
        try:
            teardown.check_gate(request, _get_active_tenant(request), obj)
        except Exception:  # noqa: BLE001 - a refusal is just "no"
            return False
        return True

    def get_object_count(self, obj) -> int:
        n = getattr(obj, "object_count_annotated", None)
        return n if n is not None else obj.items.count()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_objects(self, obj):
        """On one deployment only: what it made, each object checked against
        what the caller may view. A row they may not see says so and keeps
        its name back; a deleted one is marked gone."""
        view = self.context.get("view")
        if getattr(view, "action", None) not in ("retrieve", "deploy"):
            return None
        from django.apps import apps as django_apps

        from auth_api.rbac import ViewableRows

        request = self.context.get("request")
        rows = list(obj.items.all())
        viewable = ViewableRows(request.user, _get_active_tenant(request))
        by_type: dict[str, list] = {}
        for r in rows:
            by_type.setdefault(r.object_type, []).append(r.object_id)
        alive: dict[str, set] = {}
        for label, ids in by_type.items():
            try:
                model = django_apps.get_model(label)
            except (LookupError, ValueError):
                alive[label] = set()
                continue
            alive[label] = set(model._default_manager.filter(pk__in=ids)
                               .values_list("pk", flat=True))
            viewable.prime(label.split(".")[-1], ids)
        out = []
        for r in rows:
            slug = r.object_type.split(".")[-1]
            visible = viewable.may_view(slug, r.object_id)
            out.append({
                "kind": r.kind,
                "ref": r.ref,
                "object_type": r.object_type,
                "id": str(r.object_id) if visible else None,
                "name": r.name if visible else "",
                "hidden": not visible,
                "exists": r.object_id in alive.get(r.object_type, set()),
                "role": r.role,
            })
        return out


class BlueprintDeploymentViewSet(TenantScopedReadViewSet):
    queryset = BlueprintDeployment.objects.select_related(
        "blueprint", "site", "location", "created_by", "removed_by").order_by("-created_at")
    serializer_class = BlueprintDeploymentSerializer
    pagination_class = StandardPagination
    # Reading a deployment is enough to ask; removing checks deploy on
    # blueprints at its site and delete on every object (blueprints.teardown).
    rbac_action_map = {"removal": "view", "remove": "view", "compare": "view",
                       "for_object": "view"}

    @classmethod
    def visible(cls, request):
        """The deployments ``request`` may view, as the list reads them."""
        vs = cls()
        vs.request = request
        vs.action = "list"
        vs.kwargs = {}
        vs.format_kwarg = None
        return TenantScopedReadViewSet.get_queryset(vs)

    @extend_schema(parameters=[
        OpenApiParameter(k, OpenApiTypes.UUID, OpenApiParameter.QUERY)
        for k in ("blueprint", "site")
    ] + [OpenApiParameter(k, OpenApiTypes.STR, OpenApiParameter.QUERY)
         for k in ("search", "state")])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = super().get_queryset().annotate(
            object_count_annotated=Count("items", distinct=True))
        if not self.request:
            return qs
        params = self.request.query_params
        for key in ("blueprint", "site"):
            v = _uuid_param(params, key)
            if v:
                qs = qs.filter(**{f"{key}_id": v})
        s = params.get("search", "").strip()
        if s:
            qs = qs.filter(Q(blueprint_name__icontains=s) | Q(site__name__icontains=s))
        state = params.get("state", "").strip()
        if state:
            qs = qs.filter(state=state)
        return qs

    def _include(self, request):
        raw = (request.query_params.get("include", "") if request.method == "GET"
               else (request.data or {}).get("include") or [])
        if isinstance(raw, str):
            raw = [x for x in raw.split(",") if x]
        if not isinstance(raw, list) or len(raw) > 1000:
            raise ValidationError({"include": "A list of object keys."})
        return [str(x) for x in raw]

    @extend_schema(summary="What removing the deployment would delete and keep",
                   parameters=[OpenApiParameter("include", OpenApiTypes.STR,
                                                OpenApiParameter.QUERY)],
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="removal")
    def removal(self, request, pk=None):
        dep = self.get_object()
        return Response(teardown.review(request, self._tenant(), dep, self._include(request)))

    @extend_schema(
        summary="Remove what the deployment made",
        request=inline_serializer(name="BlueprintRemoveRequest", fields={
            "token": serializers.CharField(),
            "include": serializers.ListField(child=serializers.CharField(), required=False)}),
        responses={200: OpenApiTypes.OBJECT, 409: OpenApiTypes.OBJECT},
    )
    @action(detail=True, methods=["post"], url_path="remove")
    def remove(self, request, pk=None):
        dep = self.get_object()
        token = str((request.data or {}).get("token") or "")
        try:
            result = teardown.remove(request, self._tenant(), dep, token, self._include(request))
        except teardown.Stale as stale:
            reason = "Something changed since the review. Check the fresh review."
            return Response({"detail": reason, "reason": reason, "review": stale.review},
                            status=drf_status.HTTP_409_CONFLICT)
        dep.refresh_from_db()
        return Response({**result, "deployment": self.get_serializer(dep).data})

    @extend_schema(summary="Compare the deployment with its blueprint",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="compare")
    def compare(self, request, pk=None):
        dep = self.get_object()
        return Response(drift.compare(request, self._tenant(), dep))

    @extend_schema(summary="The deployments that made or adopted one object",
                   parameters=[OpenApiParameter("object_type", OpenApiTypes.STR,
                                                OpenApiParameter.QUERY),
                               OpenApiParameter("object_id", OpenApiTypes.UUID,
                                                OpenApiParameter.QUERY)],
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"], url_path="for-object")
    def for_object(self, request):
        """One query: the visible deployments that recorded this object."""
        from audit.api import _can_view_object
        from auth_api.object_types import label_for

        label = label_for(request.query_params.get("object_type", ""))
        oid = _uuid_param(request.query_params, "object_id")
        if label is None or not oid or not _can_view_object(request, label, str(oid)):
            return Response({"results": []})
        visible = TenantScopedReadViewSet.get_queryset(self)
        items = (BlueprintDeploymentObject.objects
                 .filter(tenant=self._tenant(), object_type=label, object_id=oid,
                         deployment__in=visible)
                 .select_related("deployment__site").order_by("-deployment__created_at")[:5])
        return Response({"results": [
            {"id": str(i.deployment_id), "numid": i.deployment.numid,
             "blueprint_name": i.deployment.blueprint_name, "state": i.deployment.state,
             "site": i.deployment.site.name, "role": i.role}
            for i in items]})

    def _tenant(self):
        from rest_framework.exceptions import PermissionDenied

        tenant = _get_active_tenant(self.request)
        if tenant is None:
            raise PermissionDenied("No active tenant selected.")
        return tenant
