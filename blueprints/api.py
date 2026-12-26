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

import uuid

from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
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
from auth_api.people_scope import current as people_now

from . import capture as capture_mod
from . import drift, engine, files, parts, schema, staging, teardown, upgrade, versions
from . import includes as including
from .models import (
    Blueprint,
    BlueprintDeployment,
    BlueprintDeploymentObject,
    BlueprintVersion,
)


def _user_ref(user):
    found = people_now().person(user)
    return found and {**found, "name": found["display_name"]}


class BlueprintSerializer(OwningSiteSerializerMixin, NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True, max_length=128)
    body = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    #: Kept on the version this save writes, when it changes the body.
    version_note = serializers.CharField(required=False, allow_blank=True, write_only=True,
                                         max_length=versions.MAX_NOTE)
    summary_text = serializers.SerializerMethodField()
    deployment_count = serializers.SerializerMethodField()
    can_deploy = serializers.SerializerMethodField()

    class Meta:
        model = Blueprint
        fields = [
            "id", "numid", "name", "slug", "description", "body", "version",
            "parameters", "summary", "summary_text", "owning_site", "owning_site_id",
            "deployment_count", "can_deploy", "created_at", "updated_at", "version_note",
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

    def validate(self, attrs):
        """The body is checked here, not per field: an include may use a
        blueprint global or local to this one's own site, which is known
        only once ``owning_site_id`` is read."""
        attrs = super().validate(attrs)
        inst = self.instance
        moved = (inst is not None and "owning_site" in attrs
                 and attrs["owning_site"] != inst.owning_site)
        if "body" in attrs or moved:
            site = attrs["owning_site"] if "owning_site" in attrs else (
                inst.owning_site if inst is not None else None)
            # A new scope re-checks the stored body's includes too.
            body = attrs["body"] if "body" in attrs else inst.body
            found = check_includes(self.context.get("request"), body, site, inst)
            if found["errors"]:
                raise serializers.ValidationError({"body": [
                    f"{e['where']}: {e['message']}" for e in found["errors"]]})
            if "body" in attrs:
                self._analysed = found
        return attrs

    def _apply_body(self, validated):
        if "body" not in validated:
            if self.instance is None:
                validated["body"] = ""
                validated["parameters"], validated["summary"] = [], {}
            return
        found = getattr(self, "_analysed", None)
        if found is None:
            found = schema.analyse(validated["body"])
        validated["parameters"] = found["parameters"]
        validated["summary"] = found["summary"]
        if self.instance is not None and validated["body"] != self.instance.body:
            validated["version"] = self.instance.version + 1

    def _saving(self, validated_data):
        request = self.context.get("request")
        note = validated_data.pop("version_note", "")
        return versions.saving(getattr(request, "user", None), note)

    def create(self, validated_data):
        self._apply_body(validated_data)
        with self._saving(validated_data):
            return super().create(validated_data)

    def update(self, instance, validated_data):
        with transaction.atomic():
            # Saves of one blueprint take turns, so each raises the version
            # from the one before it.
            instance.refresh_from_db(from_queryset=Blueprint.objects.select_for_update())
            self._apply_body(validated_data)
            with self._saving(validated_data):
                return super().update(instance, validated_data)


def check_includes(request, body, site, instance=None) -> dict:
    """:func:`schema.analyse` with the blueprint's includes read as the
    caller, global or local to ``site`` (the blueprint's own scope)."""
    resolver = including.Live(request, _get_active_tenant(request) if request else None,
                              site=site)
    return schema.analyse(body, includes=resolver,
                          chain=(instance.slug,) if instance is not None else ())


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


def plan_details(request, tenant, context, payload) -> dict:
    """The planned change's own fields of a stage request (``task``,
    ``title``, ``planned_for``, ``note``, ``responsible``), checked by its
    own serializer: the task in this tenant and viewable, the responsible
    person a member."""
    from auth_api import rbac
    from planning.models import Task
    from planning.serializers import PlannedChangeSerializer

    body = request.data if isinstance(request.data, dict) else {}
    meta = PlannedChangeSerializer(
        data={"object_type": staging.OBJECT_TYPE, "kind": "create", "payload": payload,
              **{k: body[k] for k in ("task", "title", "planned_for", "note",
                                      "responsible") if k in body}},
        context=context)
    meta.is_valid(raise_exception=True)
    details = {k: meta.validated_data[k] for k in (
        "task", "title", "planned_for", "note", "responsible")
        if k in meta.validated_data}
    task = details.get("task")
    if task is not None and not rbac.restrict_queryset(
            Task.objects.filter(pk=task.pk, tenant=tenant),
            request.user, tenant, "task", "view").exists():
        raise ValidationError({"task": "Task is not in this tenant."})
    return details


class _Readable(serializers.Serializer):
    """What is typed at a deploy, in dictionaries whose contents no field
    checks: half a character in there would end in no answer at all (#605)."""

    def to_internal_value(self, data):
        for key in ("values", "overrides", "adopt"):
            if isinstance(data, dict) and (problem := schema.first_unusable(data.get(key))):
                raise ValidationError({key: problem[:1].upper() + problem[1:]})
        return super().to_internal_value(data)


class _UpgradeSerializer(_Readable):
    #: The version to upgrade to; the blueprint's current one when left out.
    version = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    values = serializers.DictField(required=False)
    token = serializers.CharField(required=False, allow_blank=True)
    overrides = serializers.DictField(required=False)
    adopt = serializers.ListField(child=serializers.CharField(max_length=200),
                                  required=False, max_length=500)
    #: Conflict rows whose hand edit is overwritten, by ``key``.
    overwrite = serializers.ListField(child=serializers.CharField(max_length=64),
                                      required=False, max_length=1000)
    #: Rows gone from the blueprint to delete, by ``key``.
    remove = serializers.ListField(child=serializers.CharField(max_length=64),
                                   required=False, max_length=1000)


class _StageUpgradeSerializer(_UpgradeSerializer):
    task = serializers.UUIDField(required=False, allow_null=True)
    title = serializers.CharField(required=False, allow_blank=True, max_length=120)
    planned_for = serializers.DateField(required=False, allow_null=True)
    responsible = serializers.IntegerField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=255)


class _TargetSerializer(_Readable):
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
    rbac_action_map = {
        "plan": "view", "deploy": "view", "check": "view", "stage": "view", "drift": "view",
        "kinds": "view", "parse": "view", "dump": "view",
        "versions": "view", "version": "view", "version_diff": "view", "export": "view",
        "used_by": "view",
        "restore_version": "change",
        "import_file": "add", "capture": "add",
    }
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
        if params.get("global") == "1":
            qs = qs.filter(owning_site__isnull=True)
        return qs

    def check_locality_change(self, obj, site) -> None:
        """Promote and assign-site keep the includes valid: a global
        blueprint includes only global ones, a local one also its site's."""
        found = check_includes(self.request, obj.body, site, obj)
        if found["errors"]:
            raise ValidationError({"body": [
                f"{e['where']}: {e['message']}" for e in found["errors"]]})

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        _slug_for(serializer, tenant)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        _slug_for(serializer, self._tenant_or_403())
        serializer.save()

    def _editor_includes(self):
        """The editor's check reads included blueprints the caller may view,
        global or local to any site; saving holds it to its own site."""
        return including.Live(self.request, self._tenant_or_403(), any_site=True)

    def _check_site(self, raw):
        """A site of this tenant the caller may view, for ``check/``."""
        from auth_api import rbac

        tenant = self._tenant_or_403()
        try:
            pk = uuid.UUID(str(raw))
        except ValueError:
            raise ValidationError({"owning_site_id": "A site id."}) from None
        site = rbac.restrict_queryset(Site.objects.filter(pk=pk, tenant=tenant),
                                      self.request.user, tenant, "site", "view").first()
        if site is None:
            raise ValidationError({"owning_site_id": "Pick a site of this tenant you can see."})
        return site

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
            "body": serializers.CharField(allow_blank=True),
            "owning_site_id": serializers.UUIDField(required=False, allow_null=True)}),
        responses={200: OpenApiTypes.OBJECT},
    )
    @action(detail=False, methods=["post"], url_path="check")
    def check(self, request):
        """``{parameters, summary, summary_text, errors}`` for a body; nothing
        is saved. The editor calls it as you type. With ``owning_site_id``
        the includes are held to that scope, as saving a blueprint local to
        that site would."""
        data = request.data or {}
        body = data.get("body", "")
        if not isinstance(body, str):
            raise ValidationError({"body": "Text."})
        if data.get("owning_site_id"):
            found = check_includes(request, body, self._check_site(data["owning_site_id"]))
        else:
            found = schema.analyse(body, includes=self._editor_includes())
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
        blueprint = self.get_object()
        tenant, site, location, values, token = self._target(request)
        details = plan_details(request, tenant, self.get_serializer_context(),
                               {"blueprint": str(blueprint.pk)})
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

    # ── The builder: the schema's key lists, and YAML <-> plain document ──

    @extend_schema(summary="What a body may hold, for the builder",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"], url_path="kinds")
    def kinds(self, request):
        """Each kind's fields and their kinds, the required ones, and each
        parameter type's own keys - straight from :mod:`blueprints.schema`,
        so a new key shows up in the builder as a plain field."""
        return Response({
            "kinds": {k: {"fields": dict(fields), "required": list(schema.REQUIRED[k]),
                          "label": schema.KIND_LABELS.get(k, (k, k))[0]}
                      for k, fields in schema.KINDS.items()},
            "entry_keys": ["ref", "count", "when"],
            "include_keys": list(schema.INCLUDE_KEYS),
            "max_depth": schema.MAX_DEPTH,
            "parameter_types": list(schema.PARAM_TYPES),
            "parameter_keys": {t: sorted(schema._PARAM_KEYS.get(t, set()))
                               for t in schema.PARAM_TYPES},
            "parameter_common": sorted(schema._PARAM_KEYS["common"]),
            "object_types": schema.OBJECT_TYPES,
            "port_kinds": list(schema.PORT_KINDS),
            "max_objects": schema.MAX_OBJECTS,
            "max_parameters": schema.MAX_PARAMETERS,
        })

    @extend_schema(
        summary="A body as a plain document, for the builder",
        request=inline_serializer(name="BlueprintParseRequest", fields={
            "body": serializers.CharField(allow_blank=True)}),
        responses={200: OpenApiTypes.OBJECT},
    )
    @action(detail=False, methods=["post"], url_path="parse")
    def parse(self, request):
        """``{document: {parameters, objects}, error}``: the body read with
        the schema's safe loader; ``document`` is null when it can't be read."""
        body = (request.data or {}).get("body", "")
        if not isinstance(body, str):
            raise ValidationError({"body": "Text."})
        try:
            doc = schema.load(body)
        except schema.BlueprintError as exc:
            return Response({"document": None, "error": str(exc)})
        return Response({"document": doc, "error": None})

    @extend_schema(
        summary="A plain document as a body, checked",
        request=inline_serializer(name="BlueprintDumpRequest", fields={
            "document": serializers.DictField()}),
        responses={200: OpenApiTypes.OBJECT},
    )
    @action(detail=False, methods=["post"], url_path="dump")
    def dump(self, request):
        """The builder's document written as YAML, with the same check as
        ``check/``: ``{body, parameters, summary, summary_text, errors}``."""
        doc = (request.data or {}).get("document")
        if not isinstance(doc, dict) or set(doc) - {"parameters", "objects"}:
            raise ValidationError({"document": "A mapping with parameters and objects."})
        try:
            files.check_document(doc)
            doc = schema._plain(doc)
        except (schema.BlueprintError, files.FileError) as exc:
            raise ValidationError({"document": str(exc)}) from None
        body = files.dump(doc)
        if len(body) > schema.MAX_BODY:
            raise ValidationError({"document": (
                f"The body would be longer than {schema.MAX_BODY // 1024} KB.")})
        found = schema.analyse(body, includes=self._editor_includes())
        found["summary_text"] = schema.summary_text(found["summary"])
        found["body"] = body
        return Response(found)

    @extend_schema(summary="The blueprints that include this one",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="used-by")
    def used_by(self, request, pk=None):
        """``{results: [{id, numid, name, slug, version}], truncated}``: the
        blueprints the caller may view that include this one by its slug;
        ``truncated`` when the scan stopped before reading every candidate."""
        blueprint = self.get_object()
        parents, truncated = including.used_by(blueprint, super().get_queryset())
        return Response({"results": [{"id": str(b.pk), "numid": b.numid, "name": b.name,
                                      "slug": b.slug, "version": b.version} for b in parents],
                         "truncated": truncated})

    # ── Versions ──

    def _version(self, blueprint, number) -> BlueprintVersion:
        v = blueprint.versions.filter(version=number).select_related("created_by").first()
        if v is None:
            from rest_framework.exceptions import NotFound

            raise NotFound("No such version.")
        return v

    def _version_row(self, v, blueprint, counts):
        return {
            "id": str(v.pk), "version": v.version, "note": v.note,
            "created_by": _user_ref(v.created_by), "created_at": v.created_at,
            "deployments": counts.get(v.version, 0),
            "current": v.version == blueprint.version and v.body == blueprint.body,
        }

    @extend_schema(summary="A blueprint's saved versions",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="versions")
    def versions(self, request, pk=None):
        """Newest first, without bodies; ``deployments`` counts those whose
        body is that version's."""
        blueprint = self.get_object()
        counts = versions.deployment_counts(blueprint)
        rows = blueprint.versions.select_related("created_by").defer("body")
        return Response([self._version_row(v, blueprint, counts) for v in rows])

    @extend_schema(summary="One saved version, with its body",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path=r"versions/(?P<number>\d{1,9})")
    def version(self, request, pk=None, number=None):
        blueprint = self.get_object()
        v = self._version(blueprint, int(number))
        row = self._version_row(v, blueprint, versions.deployment_counts(blueprint))
        row["body"] = v.body
        return Response(row)

    @extend_schema(
        summary="Line diff of two saved versions",
        parameters=[OpenApiParameter("from", OpenApiTypes.INT, OpenApiParameter.QUERY),
                    OpenApiParameter("to", OpenApiTypes.INT, OpenApiParameter.QUERY)],
        responses={200: OpenApiTypes.OBJECT},
    )
    @action(detail=True, methods=["get"], url_path="versions/diff")
    def version_diff(self, request, pk=None):
        """``{from, to, diff, too_large, added, removed}`` - the unified diff
        the stored device configs show."""
        from oxidized.configs import unified_diff

        blueprint = self.get_object()
        numbers = {}
        for key in ("from", "to"):
            raw = request.query_params.get(key, "")
            if not files.NUMBER_RE.fullmatch(raw):
                raise ValidationError({key: "A version number."})
            numbers[key] = int(raw)
        old = self._version(blueprint, numbers["from"])
        new = self._version(blueprint, numbers["to"])
        diff = unified_diff(old.body, new.body, f"v{old.version}", f"v{new.version}")
        return Response({"from": old.version, "to": new.version, **diff})

    @extend_schema(summary="Save a saved version's body as a new version",
                   request=None, responses={200: BlueprintSerializer})
    @action(detail=True, methods=["post"], url_path=r"versions/(?P<number>\d{1,9})/restore")
    def restore_version(self, request, pk=None, number=None):
        """The body goes through the serializer as an edit would: the same
        check, ``change`` on this blueprint, a change-log entry with the
        cause *Restored v<n>*. The history is kept; this is a new version."""
        from audit.context import cause

        blueprint = self.get_object()
        v = self._version(blueprint, int(number))
        with transaction.atomic(), cause(f"Restored v{v.version}"):
            blueprint.refresh_from_db(from_queryset=Blueprint.objects.select_for_update())
            if v.body == blueprint.body:
                raise ValidationError({"detail": "That is the body the blueprint has now."})
            ser = self.get_serializer(
                blueprint, data={"body": v.body, "version_note": f"Restored v{v.version}"},
                partial=True)
            ser.is_valid(raise_exception=True)
            self.perform_update(ser)
            self._assert_write_in_site_scope(Response(ser.data), "change")
        return Response(ser.data)

    # ── Files ──

    @extend_schema(summary="The blueprint as a .yaml file",
                   responses={(200, "application/yaml"): OpenApiTypes.STR})
    @action(detail=True, methods=["get"], url_path="export")
    def export(self, request, pk=None):
        blueprint = self.get_object()
        resp = HttpResponse(files.export_text(blueprint),
                            content_type="application/yaml; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{files.filename(blueprint)}"'
        return resp

    @extend_schema(
        summary="Add a blueprint from a .yaml file",
        request=inline_serializer(name="BlueprintImportRequest", fields={
            "text": serializers.CharField(allow_blank=True),
            "name": serializers.CharField(required=False, allow_blank=True),
            "description": serializers.CharField(required=False, allow_blank=True),
            "owning_site_id": serializers.UUIDField(required=False, allow_null=True),
        }),
        responses={201: BlueprintSerializer},
    )
    @action(detail=False, methods=["post"], url_path="import")
    def import_file(self, request):
        """The file's header gives the name and description (a ``name`` or
        ``description`` sent along wins); the body, and ``owning_site_id``
        when sent, go through the same serializer as Add blueprint."""
        from audit.context import cause

        data = request.data or {}
        try:
            found = files.read(data.get("text"))
        except files.FileError as exc:
            raise ValidationError({"text": str(exc)}) from None
        name = data.get("name") if isinstance(data.get("name"), str) else ""
        description = data.get("description")
        payload = {
            "name": (name or found["name"] or "").strip(),
            "description": description if isinstance(description, str)
            else found["description"],
            "body": found["body"],
            "version_note": (f"Imported from a file (v{found['version']})"
                             if found["version"] else "Imported from a file"),
        }
        if "owning_site_id" in data:
            # Local to a site, checked like Add blueprint's own field.
            payload["owning_site_id"] = data.get("owning_site_id")
        if not payload["name"]:
            raise ValidationError({"name": "The file has no name; give it one."})
        ser = self.get_serializer(data=payload)
        ser.is_valid(raise_exception=True)
        with transaction.atomic(), cause("Imported from a file"):
            self.perform_create(ser)
            self._assert_write_in_site_scope(Response(ser.data), "add")
        return Response(ser.data, status=drf_status.HTTP_201_CREATED)

    # ── Save a site as a blueprint ──

    @extend_schema(
        summary="Save a site as a blueprint body",
        parameters=[OpenApiParameter("site", OpenApiTypes.UUID, OpenApiParameter.QUERY)],
        request=inline_serializer(name="BlueprintCaptureRequest", fields={
            "site_id": serializers.UUIDField(),
            "include": serializers.ListField(child=serializers.CharField()),
            "as_parameters": serializers.BooleanField(required=False),
        }),
        responses={200: OpenApiTypes.OBJECT},
    )
    @action(detail=False, methods=["get", "post"], url_path="capture")
    def capture(self, request):
        """GET ``?site=``: what the site has to capture, per kind. POST: the
        body for the kinds in ``include``; nothing is saved. Only rows the
        caller may view are read."""
        tenant = self._tenant_or_403()
        raw = request.query_params.get("site") if request.method == "GET" else (
            (request.data or {}).get("site_id"))
        try:
            site_id = uuid.UUID(str(raw))
        except ValueError:
            raise ValidationError({"site_id": "Pick a site."}) from None
        site = capture_mod.visible_site(request, tenant, site_id)
        if site is None:
            raise ValidationError({"site_id": "Pick a site of this tenant you can see."})
        if request.method == "GET":
            return Response(capture_mod.available(request, tenant, site))
        include = (request.data or {}).get("include")
        if not isinstance(include, list) or not include or \
                not set(include) <= set(capture_mod.KINDS):
            raise ValidationError({"include": (
                f"Tick at least one of {', '.join(capture_mod.KINDS)}.")})
        try:
            out = capture_mod.capture(
                request, tenant, site, set(include),
                as_parameters=bool((request.data or {}).get("as_parameters")))
        except capture_mod.CaptureError as exc:
            raise ValidationError({"include": str(exc)}) from None
        return Response(out)



class BlueprintDeploymentSerializer(NumIdModelSerializer):
    blueprint = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    summary = serializers.SerializerMethodField()
    summary_text = serializers.SerializerMethodField()
    parts = serializers.SerializerMethodField()
    objects = serializers.SerializerMethodField()
    object_count = serializers.SerializerMethodField()
    removed_by = serializers.SerializerMethodField()
    planned_change = serializers.SerializerMethodField()
    can_remove = serializers.SerializerMethodField()
    version = serializers.SerializerMethodField()
    includes = serializers.SerializerMethodField()
    upgrade = serializers.SerializerMethodField()
    can_upgrade = serializers.SerializerMethodField()
    planned_upgrade = serializers.SerializerMethodField()
    revisions = serializers.SerializerMethodField()

    class Meta:
        model = BlueprintDeployment
        fields = [
            "id", "numid", "blueprint", "blueprint_name", "blueprint_version", "site", "location",
            "values", "summary", "summary_text", "cause", "created_by", "created_at",
            "state", "applied_at", "removed_at", "removed_by", "planned_change", "can_remove",
            "object_count", "objects", "parts", "body", "version", "includes",
            "upgrade", "can_upgrade", "planned_upgrade", "revisions",
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_version(self, obj):
        """The saved version this deployment's body is, on one deployment
        only; null when the blueprint has no such version any more."""
        view = self.context.get("view")
        if getattr(view, "action", None) not in ("retrieve", "deploy"):
            return None
        v = versions.version_of(obj)
        return {"id": str(v.pk), "version": v.version} if v else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_includes(self, obj):
        """The included blueprints as deployed: ``path``, ``name``,
        ``version``; their bodies stay on the server."""
        return including.public_groups(obj.includes)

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

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_summary(self, obj):
        """How many of each kind it made; the parts list is ``parts``."""
        return {k: v for k, v in (obj.summary or {}).items() if k != "parts"}

    def get_summary_text(self, obj) -> str:
        return schema.summary_text(obj.summary or {})

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_parts(self, obj):
        """On one deployment only: what it made, counted
        (:mod:`blueprints.parts`)."""
        if getattr(self.context.get("view"), "action", None) not in ("retrieve", "deploy"):
            return None
        return parts.deployment_parts(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_removed_by(self, obj):
        return _user_ref(obj.removed_by)

    def _one(self) -> bool:
        return getattr(self.context.get("view"), "action", None) in (
            "retrieve", "deploy", "stage", "remove")

    def _may_see(self, pc) -> bool:
        """Whether the caller may view the planned change ``pc``: a view on
        the deployment alone does not show its title, task or board."""
        from auth_api import rbac
        from planning import access
        from planning.models import PlannedChange

        request = self.context.get("request")
        user = getattr(request, "user", None)
        tenant = _get_active_tenant(request)
        if user is None or tenant is None or not rbac.has_action(
                user, tenant, "plannedchange", "view"):
            return False
        return access.fence(PlannedChange.objects.filter(pk=pc.pk), user, tenant).exists()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_planned_change(self, obj):
        """On one deployment: the planned change it was staged as, if any."""
        if not self._one():
            return None
        pc = staging.planned_change_of(obj)
        if pc is None or not self._may_see(pc):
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

    def _request_tenant(self):
        request = self.context.get("request")
        return request, _get_active_tenant(request) if request is not None else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_upgrade(self, obj):
        """On one deployment: ``{to, behind, includes}`` when its blueprint,
        or a blueprint it includes, has a newer version; else null."""
        if not self._one():
            return None
        request, tenant = self._request_tenant()
        if tenant is None:
            return None
        return upgrade.available(request, tenant, obj)

    def get_can_upgrade(self, obj) -> bool:
        """Whether the caller may deploy its blueprint at its site, which
        upgrading needs; each object's rights are checked by the review."""
        if not self._one() or obj.state != BlueprintDeployment.APPLIED or obj.blueprint is None:
            return False
        request, tenant = self._request_tenant()
        try:
            upgrade.check_gate(request, tenant, obj, obj.blueprint)
        except Exception:  # noqa: BLE001 - a refusal is just "no"
            return False
        return True

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_planned_upgrade(self, obj):
        """On one deployment: its open planned upgrade, if any."""
        if not self._one():
            return None
        pc = upgrade.open_upgrade(obj)
        if pc is None or not self._may_see(pc):
            return None
        return {"id": str(pc.pk), "title": pc.title, "state": pc.state,
                "version": (pc.payload or {}).get("version"),
                "task": str(pc.task_id) if pc.task_id else None,
                "board": str(pc.task.board_id) if pc.task_id else None}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_revisions(self, obj):
        """On one deployment: its upgrades, newest first."""
        if not self._one():
            return None
        return [{"id": str(r.pk), "from_version": r.from_version, "to_version": r.to_version,
                 "created_at": r.created_at, "created_by": _user_ref(r.created_by),
                 "changes": r.changes, "cause": r.cause}
                for r in obj.revisions.select_related("created_by")]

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
        groups = (obj.includes or {}).get("groups") if isinstance(obj.includes, dict) else None
        out = []
        for r in rows:
            slug = r.object_type.split(".")[-1]
            visible = viewable.may_view(slug, r.object_id)
            group = including.group_of(groups, r.position) if groups else None
            out.append({
                "include": group["path"] if group else "",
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
    # Upgrading checks deploy on its blueprint at its site, and each
    # object's add, change and delete (blueprints.upgrade).
    rbac_action_map = {"removal": "view", "remove": "view", "compare": "view",
                       "for_object": "view", "upgrade_plan": "view", "upgrade": "view",
                       "stage_upgrade": "view"}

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
        if params.get("person"):
            qs = qs.filter(people_now().asked(
                "created_by", params["person"], self.request.user))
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

    # ── Upgrade ──

    def _upgrade_args(self, request, serializer=_UpgradeSerializer):
        dep = self.get_object()
        ser = serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        target = upgrade.target_of(dep, data.get("version"))
        kw = {"overrides": data.get("overrides") or {}, "adopt": data.get("adopt") or [],
              "overwrite": data.get("overwrite") or [], "remove": data.get("remove") or []}
        return dep, target, data.get("values") or {}, data.get("token") or "", kw

    @staticmethod
    def _upgrade_conflict(conflict):
        return Response({"detail": conflict.reason, "reason": conflict.reason,
                         "plan": conflict.plan.as_dict()},
                        status=drf_status.HTTP_409_CONFLICT)

    @extend_schema(summary="Review an upgrade to a newer version of the blueprint",
                   request=_UpgradeSerializer, responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="upgrade-plan")
    def upgrade_plan(self, request, pk=None):
        dep, target, values, _token, kw = self._upgrade_args(request)
        return Response(upgrade.run(request, self._tenant(), dep, target, values,
                                    **kw).as_dict())

    @extend_schema(summary="Apply a reviewed upgrade", request=_UpgradeSerializer,
                   responses={200: OpenApiTypes.OBJECT, 409: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="upgrade")
    def upgrade(self, request, pk=None):
        dep, target, values, token, kw = self._upgrade_args(request)
        try:
            result = upgrade.run(request, self._tenant(), dep, target, values, commit=True,
                                 token=token, **kw)
        except upgrade.Conflict as conflict:
            return self._upgrade_conflict(conflict)
        dep.refresh_from_db()
        return Response({**result.as_dict(), "deployment": self.get_serializer(dep).data})

    @extend_schema(summary="Stage a reviewed upgrade as a planned change",
                   request=_StageUpgradeSerializer,
                   responses={201: OpenApiTypes.OBJECT, 409: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="stage-upgrade")
    def stage_upgrade(self, request, pk=None):
        dep, target, values, token, kw = self._upgrade_args(request, _StageUpgradeSerializer)
        tenant = self._tenant()
        details = plan_details(request, tenant, self.get_serializer_context(),
                               {"deployment": str(dep.pk)})
        try:
            pc = upgrade.stage(request, tenant, dep, target, values, token, details, **kw)
        except upgrade.Conflict as conflict:
            return self._upgrade_conflict(conflict)
        return Response({"planned_change": {
            "id": str(pc.pk), "title": pc.title,
            "task": str(pc.task_id) if pc.task_id else None,
            "board": str(pc.task.board_id) if pc.task_id else None}},
            status=drf_status.HTTP_201_CREATED)

    def _tenant(self):
        from rest_framework.exceptions import PermissionDenied

        tenant = _get_active_tenant(self.request)
        if tenant is None:
            raise PermissionDenied("No active tenant selected.")
        return tenant
