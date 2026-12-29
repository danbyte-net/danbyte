"""Webhooks admin API - tenant-scoped CRUD + a synchronous test-fire."""
from __future__ import annotations

import uuid as _uuid_mod

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from api.bulk_edit import BulkEditMixin, BulkEditSpec
from api.serializers import TenantScopedModelSerializer, TenantScopedPrimaryKeyRelatedField
from api.viewsets import TenantScopedViewSet
from auth_api.object_types import PERSONAL_TYPES
from core.hidden_fields import PermissionHiddenFieldsMixin
from core.stored_secret import require_again
from scripting.models import Script

from . import awx
from .models import DeviceConfigSnapshot, DeviceConfigState, Webhook
from .provision import audit_result
from .script_targets import CALLBACK_KINDS, declares_device_ids, may_start
from .webhooks import deliver_webhook


class WebhookSerializer(serializers.ModelSerializer):
    json_texts = ("object_types",)

    # Write-only signing secret; reads expose a boolean instead.
    secret = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    secret_set = serializers.SerializerMethodField()
    # Headers routinely carry an Authorization value, so they are written
    # and never read back (#191): the response says whether any are set and
    # names them. Blank on update keeps the stored headers; null clears them.
    additional_headers = serializers.CharField(
        write_only=True, required=False, allow_blank=True, allow_null=True,
        trim_whitespace=False,
    )
    additional_headers_set = serializers.SerializerMethodField()
    additional_header_names = serializers.SerializerMethodField()

    def get_secret_set(self, obj) -> bool:
        return bool(obj.secret)

    def get_additional_headers_set(self, obj) -> bool:
        return bool(obj.additional_headers)

    def get_additional_header_names(self, obj) -> list[str]:
        # Only a well-formed "Name: value" line has a name; a bare token on
        # its own line (a folded header) is a value and stays hidden (#194).
        names = []
        for line in (obj.additional_headers or "").splitlines():
            if ":" not in line:
                continue
            name = line.split(":", 1)[0].strip()
            if name:
                names.append(name)
        return names

    def create(self, validated):
        if validated.get("additional_headers") is None:
            validated["additional_headers"] = ""
        return super().create(validated)

    def validate_object_types(self, value):
        if not isinstance(value, list) or not value:
            raise serializers.ValidationError("Pick at least one object type.")
        if set(map(str, value)) & set(PERSONAL_TYPES):
            raise serializers.ValidationError("Reported problems are not sent to webhooks.")
        return value

    def validate(self, attrs):
        # The signing secret never travels, only a signature made with it.
        # The headers do. ``null`` clears them, blank keeps them.
        headers = attrs.get("additional_headers", "")
        require_again(
            "additional_headers", self.instance, attrs,
            given=headers is None or headers,
            stored=self.instance and self.instance.additional_headers,
            urls=("payload_url",), checks=("ssl_verification",),
        )
        return attrs

    def update(self, instance, validated):
        # A blank secret on update leaves the stored one untouched.
        if validated.get("secret", None) == "":
            validated.pop("secret", None)
        if "additional_headers" in validated:
            if validated["additional_headers"] is None:
                validated["additional_headers"] = ""
            elif validated["additional_headers"] == "":
                validated.pop("additional_headers")
        return super().update(instance, validated)

    class Meta:
        model = Webhook
        fields = ["id", "name", "enabled", "object_types", "on_create",
                  "on_update", "on_delete", "on_import", "payload_url", "http_method",
                  "http_content_type", "secret", "secret_set",
                  "additional_headers", "additional_headers_set",
                  "additional_header_names", "ssl_verification",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "secret_set", "additional_headers_set",
                            "additional_header_names", "created_at", "updated_at"]


class WebhookViewSet(BulkEditMixin, TenantScopedViewSet):
    queryset = Webhook.objects.all().order_by("name")
    serializer_class = WebhookSerializer
    # The URL, the secret and the headers belong to one webhook: not bulk
    # edits, and never read back.
    bulk_edit = BulkEditSpec(
        fields=("enabled", "on_create", "on_update", "on_delete", "on_import"), tags=False
    )

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(payload_url__icontains=s)
        return qs

    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Fire a sample delivery synchronously and return the result."""
        hook = self.get_object()
        result = deliver_webhook(
            str(hook.id),
            "test",
            "webhook",
            str(hook.id),
            {"message": "This is a test delivery from Danbyte."},
        )
        return Response(result)


# ─── Automation targets + deploy runs (Phase 2) ──────────────────────────────
from .models import AutomationTarget, DeployRun  # noqa: E402


class AutomationTargetSerializer(serializers.ModelSerializer):
    json_texts = ("object_types",)

    token = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    token_set = serializers.SerializerMethodField()
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    # A plain CharField (not the model's ChoiceField) so plugin-registered
    # automation kinds validate; the built-ins awx/webhook/script are too.
    kind = serializers.CharField()
    # Only the active tenant's scripts resolve; a foreign id is a 400 here.
    script = TenantScopedPrimaryKeyRelatedField(
        queryset=Script.objects.all(), required=False, allow_null=True,
    )
    script_name = serializers.CharField(source="script.name", read_only=True, default=None)
    base_url = serializers.URLField(max_length=512, required=False, allow_blank=True)

    def get_token_set(self, obj) -> bool:
        return bool(obj.token)

    def validate_kind(self, value):
        from .providers import automation_kinds, automation_provider

        if automation_provider(value) is None:
            raise serializers.ValidationError(
                f"Unknown automation kind '{value}'. Available: "
                f"{', '.join(automation_kinds()) or '(none registered)'}."
            )
        return value

    def validate(self, attrs):
        inst = self.instance
        kind = attrs.get("kind", getattr(inst, "kind", None))
        script = attrs["script"] if "script" in attrs else getattr(inst, "script", None)
        if kind == "script":
            if script is None:
                raise serializers.ValidationError({"script": ["Pick the script to run."]})
            tenant = self._tenant()
            if tenant is None or script.tenant_id != tenant.pk:
                raise serializers.ValidationError({"script": ["Unknown script."]})
            if not declares_device_ids(script):
                raise serializers.ValidationError({"script": [
                    "This script has no device_ids parameter. Add one to its parameters "
                    "to use it as a deploy target."
                ]})
            # Choosing the script (or switching to the script kind) is what
            # needs the rights; an unrelated edit of the target does not.
            choosing = (
                inst is None or inst.kind != "script" or script.pk != inst.script_id
            )
            if choosing:
                request = self.context.get("request")
                why = may_start(getattr(request, "user", None), script)
                if why:
                    raise serializers.ValidationError({"script": [why]})
        else:
            base_url = attrs.get("base_url", getattr(inst, "base_url", ""))
            if not base_url:
                raise serializers.ValidationError({"base_url": ["This field is required."]})
            if "script" in attrs or (inst is not None and inst.script_id):
                attrs["script"] = None  # only a script target names a script
            if kind != "webhook":
                # A webhook's token only signs; every other kind sends it.
                require_again(
                    "token", inst, attrs, given=attrs.get("token"),
                    stored=inst and inst.token,
                    urls=("base_url",), address=("kind",), checks=("ssl_verify",),
                )
        self._check_old_signature(kind, attrs)
        return attrs

    def _check_old_signature(self, kind, attrs):
        """Only for a runner that was there before the new signature."""
        inst = self.instance
        if kind not in CALLBACK_KINDS:
            if attrs.get("accept_old_signature"):
                raise serializers.ValidationError({"accept_old_signature": [
                    "Only a webhook target takes signed results."]})
            if inst is not None and inst.accept_old_signature:
                attrs["accept_old_signature"] = False
        elif inst is None and attrs.get("accept_old_signature"):
            raise serializers.ValidationError({"accept_old_signature": [
                "A new target takes only the new signature."]})

    def _tenant(self):
        if self.instance is not None:
            return self.instance.tenant
        request = self.context.get("request")
        if request is None:
            return None
        from api.views import _get_active_tenant

        return _get_active_tenant(request)

    def update(self, instance, validated):
        if validated.get("token", None) == "":
            validated.pop("token", None)  # blank = keep existing
        return super().update(instance, validated)

    class Meta:
        model = AutomationTarget
        fields = ["id", "name", "kind", "kind_display", "enabled", "base_url",
                  "script", "script_name",
                  "job_template_id", "token", "token_set",
                  "accept_old_signature", "old_signature_at", "ssl_verify",
                  "extra_vars", "auto_on_change", "drift_check", "object_types",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "kind_display", "token_set", "script_name",
                            "old_signature_at", "created_at", "updated_at"]


class AutomationTargetViewSet(BulkEditMixin, TenantScopedViewSet):
    queryset = AutomationTarget.objects.all().order_by("name")
    serializer_class = AutomationTargetSerializer
    # The endpoint and the token belong to one target: not bulk edits. Nor is
    # ``drift_check``: each job has to be looked at before it runs on a schedule.
    bulk_edit = BulkEditSpec(fields=("enabled", "auto_on_change"), tags=False)

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(base_url__icontains=s)
        return qs.select_related("script")

    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Reachability check - AWX /api/v2/ping/, or a HEAD to the webhook URL.
        A script target is checked without running it."""
        from core.ssrf import safe_get, safe_request

        t = self.get_object()
        if t.kind == "script":
            s = t.script
            why = (
                "No script is set." if s is None
                else f"The script {s.name} is disabled." if not s.enabled
                else "The script has no device_ids parameter." if not declares_device_ids(s)
                else may_start(request.user, s)
            )
            return Response({"ok": False, "error": why} if why else {"ok": True})
        try:
            if t.kind == "awx":
                r = safe_get(
                    t.base_url.rstrip("/") + "/api/v2/ping/",
                    headers=awx.headers(t) if t.token else {},
                    timeout=10, verify=t.ssl_verify,
                )
                ok = r.status_code == 200
                return Response({"ok": ok, "status_code": r.status_code})
            r = safe_request("HEAD", t.base_url, timeout=10, verify=t.ssl_verify)
            return Response({"ok": r.status_code < 500, "status_code": r.status_code})
        except Exception as exc:  # noqa: BLE001
            if t.kind == "awx":  # an error of a header has the token in it
                return Response({"ok": False, "error": awx.why(exc)}, status=502)
            from core.errors import NETWORK_ERRORS, public_error

            return Response({"ok": False, "error": public_error(
                exc, "The test could not run. The details are in the server log.",
                expected=NETWORK_ERRORS,
            )}, status=502)

    @action(detail=True, methods=["post"])
    def deploy(self, request, pk=None):
        """Bulk deploy: dispatch the given devices to this target in one run.

        Body: {"device_ids": ["<uuid>", ...]}. Device ids are validated against
        the caller's row/site view scope for `device` (not just the target's
        tenant) - otherwise a Site-A operator could enqueue a deploy / AWX job
        against Site-B devices they can't see.
        """
        from api.models import Device
        from auth_api import rbac

        target = self.get_object()
        if not target.enabled:
            return Response({"detail": "Target is disabled."}, status=400)
        ids = (request.data or {}).get("device_ids") or []
        if not isinstance(ids, list) or not ids:
            return Response({"detail": "device_ids must be a non-empty list."},
                            status=400)
        valid = list(
            rbac.restrict_queryset(
                Device.objects.filter(tenant=target.tenant, id__in=ids),
                request.user, target.tenant, "device", "view",
            ).values_list("id", flat=True)
        )
        if not valid:
            return Response(
                {"detail": "No matching devices in this tenant."}, status=400
            )
        from .dispatch import enqueue_deploy

        run = enqueue_deploy(target, valid, event="bulk", user=request.user,
                             dry_run=bool((request.data or {}).get("dry_run")))
        return Response(DeployRunSerializer(run).data, status=202)


#: Runs that ended without doing their work, so they can go again.
RETRY_STATUSES = ("failed", "cancelled")


class DeployRunSerializer(serializers.ModelSerializer):
    can_retry = serializers.SerializerMethodField()
    duration_ms = serializers.SerializerMethodField()
    script_run_status = serializers.CharField(
        source="script_run.status", read_only=True, default=None
    )
    target_kind = serializers.CharField(source="target.kind", read_only=True, default=None)
    job_url = serializers.SerializerMethodField()

    def get_job_url(self, obj) -> str:
        from .awx import job_url

        return job_url(obj)

    def get_can_retry(self, obj) -> bool:
        # A failed run can be re-fired only while its target still exists + is on.
        # Not one that is unknown: its job may be running.
        return bool(
            obj.status in RETRY_STATUSES and obj.target_id and obj.target
            and obj.target.enabled and obj.pipeline_run_id is None
        )

    def get_duration_ms(self, obj):
        if obj.finished_at and obj.created_at:
            return int((obj.finished_at - obj.created_at).total_seconds() * 1000)
        return None

    class Meta:
        model = DeployRun
        fields = ["id", "target", "target_name", "target_kind", "event", "device_ids",
                  "object_type", "status", "detail", "created_at", "finished_at", "attempt",
                  "retry_of", "can_retry", "duration_ms", "script_run", "script_run_status",
                  "dry_run", "pipeline_run", "pipeline_step",
                  "job_id", "job_url", "asked_at", "last_answer", "next_ask_at"]
        read_only_fields = fields


class DeployRunDetailSerializer(DeployRunSerializer):
    """One run, with the names of its objects that the reader may see."""

    objects = serializers.SerializerMethodField()

    def get_objects(self, obj) -> list[dict]:
        from .pipelines_api import object_names

        return object_names(obj, obj.device_ids, self.context.get("request"))

    class Meta(DeployRunSerializer.Meta):
        fields = [*DeployRunSerializer.Meta.fields, "objects"]
        read_only_fields = fields


class SetResultSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["succeeded", "failed"])


class DeployRunViewSet(TenantScopedViewSet):
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}
    queryset = DeployRun.objects.select_related("target", "script_run").order_by("-created_at")
    serializer_class = DeployRunSerializer
    # POST is enabled only for the `retry` and `set-result` actions - the collection stays
    # read-only (create() below 405s so the generic ModelViewSet write that
    # enabling "post" would otherwise expose can't mint blank runs).
    http_method_names = ["get", "post"]

    def create(self, request, *args, **kwargs):
        from rest_framework.exceptions import MethodNotAllowed

        raise MethodNotAllowed("POST")

    def get_queryset(self):
        qs = super().get_queryset()
        # ?device=<id> → runs that targeted that device (device_ids is JSON).
        device = self.request.query_params.get("device")
        if device:
            qs = qs.filter(device_ids__contains=device)
        # ?target=<id> → the dispatch history of one automation target (its
        # detail page). Runs whose target was deleted keep only ``target_name``,
        # so they drop out here by design.
        target = self.request.query_params.get("target")
        if target:
            try:
                qs = qs.filter(target_id=_uuid_mod.UUID(str(target)))
            except (ValueError, AttributeError, TypeError):
                qs = qs.none()
        status_ = self.request.query_params.get("status")
        if status_:
            qs = qs.filter(status=status_)
        object_type = self.request.query_params.get("object_type")
        if object_type:
            qs = qs.filter(object_type=object_type)
        return qs

    def get_serializer_class(self):
        if self.action in ("retrieve", "set_result"):
            return DeployRunDetailSerializer
        return super().get_serializer_class()

    @extend_schema(
        summary="Say how an unknown deploy run ended",
        description="Only for a run whose status is `unknown`. AWX is not asked about it "
                    "again, and a pipeline that waited for it goes on. Needs *change* on "
                    "deploy runs and sight of all devices of the run.",
        request=SetResultSerializer,
        responses={200: DeployRunDetailSerializer},
    )
    @action(detail=True, methods=["post"], url_path="set-result")
    def set_result(self, request, pk=None):
        run = self.get_object()
        ser = SetResultSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not self._sees_all_objects(request.user, run):
            return Response(
                {"detail": "This run has devices that you can't see."}, status=403)
        status = ser.validated_data["status"]
        with transaction.atomic():
            row = DeployRun.objects.select_for_update().get(pk=run.pk)
            if row.status != "unknown":
                return Response(
                    {"detail": f"This run is {row.status}. Only an unknown run can be set."},
                    status=409)
            DeployRun.objects.filter(pk=row.pk).update(
                status=status, finished_at=timezone.now(), next_ask_at=None,
                detail=f"Set to {status} by hand.\n{row.detail}"[:2000],
            )
            audit_result(request, row, status)
        from .pipelines import on_step_final

        on_step_final([run.pk])
        return Response(self.get_serializer(self.get_queryset().get(pk=run.pk)).data)

    @staticmethod
    def _sees_all_objects(user, run) -> bool:
        from api.models import Device, VirtualMachine
        from auth_api import rbac

        model, slug = (
            (VirtualMachine, "virtualmachine") if run.object_type == "virtualmachine"
            else (Device, "device")
        )
        rows = model.objects.filter(tenant_id=run.tenant_id, id__in=run.device_ids)
        seen = rbac.restrict_queryset(rows, user, run.tenant, slug, "view")
        return not rows.exclude(pk__in=seen.values("pk")).exists()

    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        """Re-fire a failed run against the same target + devices as a new run,
        linked back via ``retry_of`` and ``attempt``."""
        run = self.get_object()
        # Re-firing a deploy needs the same authority as launching one. DeployRun
        # isn't an RBAC-registered type (so it'd default open) - gate on the
        # automation target's `change` permission instead.
        from auth_api import rbac

        if not (
            request.user.is_superuser
            or rbac.has_action(
                request.user, self._tenant_or_403(), "automationtarget", "change"
            )
        ):
            return Response(
                {"detail": "You don't have permission to launch deploys."},
                status=403,
            )
        if run.status not in RETRY_STATUSES:
            return Response(
                {"detail": "Only failed and cancelled runs can be retried."}, status=400
            )
        if run.pipeline_run_id is not None:
            return Response(
                {"detail": "This run is a pipeline step. Re-run the pipeline instead."},
                status=400,
            )
        target = run.target
        if target is None or not target.enabled:
            return Response(
                {"detail": "Target is missing or disabled."}, status=400
            )
        if run.object_type == "virtualmachine":
            return self._retry_provision(request, run, target)
        from api.models import Device

        valid = list(
            rbac.restrict_queryset(
                Device.objects.filter(
                    tenant=target.tenant, id__in=run.device_ids
                ),
                request.user, target.tenant, "device", "view",
            ).values_list("id", flat=True)
        )
        if not valid:
            return Response(
                {"detail": "No matching devices in this tenant."}, status=400
            )
        from .dispatch import enqueue_deploy

        new = enqueue_deploy(
            target, valid, event=run.event,
            attempt=run.attempt + 1, retry_of=run.retry_of or run, user=request.user,
            dry_run=run.dry_run,
        )
        return Response(DeployRunSerializer(new).data, status=202)


    def _retry_provision(self, request, run, target):
        """A provision retry needs the provision grant on each VM, and only
        VMs still intended in the target's tenant go again."""
        from api.models import VirtualMachine
        from auth_api import rbac

        from .dispatch import enqueue_deploy, target_covers
        from .provision import audit_provision

        if not target_covers(target, "virtualmachine"):
            return Response(
                {"detail": f"{target.name} does not take virtual machines."}, status=400
            )
        vms = list(
            rbac.restrict_queryset(
                VirtualMachine.objects.filter(
                    tenant=target.tenant, intended=True, id__in=run.device_ids
                ),
                request.user, target.tenant, "virtualmachine", "provision",
            )
        )
        if not vms:
            return Response(
                {"detail": "No intended VM here that you may provision."}, status=403
            )
        new = enqueue_deploy(
            target, [v.id for v in vms], event=run.event,
            attempt=run.attempt + 1, retry_of=run.retry_of or run, user=request.user,
            object_type="virtualmachine", dry_run=run.dry_run,
        )
        for vm in vms:
            audit_provision(request, vm, target, new, retry_of=run)
        return Response(DeployRunSerializer(new).data, status=202)


class DeviceConfigStateSerializer(TenantScopedModelSerializer):
    template_name = serializers.CharField(
        source="template.name", read_only=True, default=None
    )

    class Meta:
        from .models import DeviceConfigState

        model = DeviceConfigState
        fields = ["id", "device", "status", "intended_config", "actual_config",
                  "diff", "source", "template", "template_name", "reported_at",
                  "updated_at"]
        read_only_fields = ["id", "status", "diff", "template_name",
                            "reported_at", "updated_at"]


class DeviceConfigStateListSerializer(serializers.ModelSerializer):
    """Light row for the tenant-wide drift list - omits the big config blobs,
    keeps just what a table needs (device name/id + status + when)."""

    device_name = serializers.CharField(source="device.name", read_only=True)
    template_name = serializers.CharField(
        source="template.name", read_only=True, default=None
    )

    class Meta:
        model = DeviceConfigState
        fields = ["id", "device", "device_name", "status", "source",
                  "template_name", "reported_at"]
        read_only_fields = fields


class DeviceConfigStateViewSet(TenantScopedViewSet):
    """Read-only tenant-wide config-drift list. Per-device read/report stays on
    the device endpoint (/api/devices/<id>/config-state/)."""

    queryset = (
        DeviceConfigState.objects.select_related("device", "template")
        .all()
        .order_by("-reported_at")
    )
    serializer_class = DeviceConfigStateListSerializer
    http_method_names = ["get"]

    def get_queryset(self):
        qs = super().get_queryset()
        status_ = self.request.query_params.get("status")
        if status_:
            qs = qs.filter(status=status_)
        object_type = self.request.query_params.get("object_type")
        if object_type:
            qs = qs.filter(object_type=object_type)
        return qs


class DeviceConfigSnapshotSerializer(PermissionHiddenFieldsMixin, serializers.ModelSerializer):
    """A drift transition. Its diff is config text: shown only to a reader
    with view_config on the device, as the device's drift state. Declared
    through ``hidden_fields`` so the export hides it the same way. Asked
    once for a whole export file (no device), only a superuser sees it."""

    class Meta:
        model = DeviceConfigSnapshot
        fields = ["id", "device", "status", "diff", "source", "created_at"]
        read_only_fields = fields

    def hidden_fields(self, obj) -> set[str]:
        from api.views import _get_active_tenant
        from auth_api import rbac

        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None:
            return {"diff"}
        if getattr(user, "is_superuser", False):
            return set()
        device = getattr(obj, "device", None) if getattr(obj, "device_id", None) else None
        if device is None:
            return {"diff"}
        seen = self.context.setdefault("_view_config", {})
        if device.pk not in seen:
            seen[device.pk] = bool(rbac.can_act_on(
                user, _get_active_tenant(request), "device", "view_config", device))
        return set() if seen[device.pk] else {"diff"}

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if "diff" not in data:
            data["diff"] = ""
            data["config_hidden"] = True
        return data


class DeviceConfigSnapshotViewSet(TenantScopedViewSet):
    """Read-only drift-transition history. Filter to one device with ?device=."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}

    queryset = DeviceConfigSnapshot.objects.select_related("device").order_by("-created_at")
    serializer_class = DeviceConfigSnapshotSerializer
    http_method_names = ["get"]

    def get_queryset(self):
        qs = super().get_queryset()
        device = self.request.query_params.get("device")
        if device:
            qs = qs.filter(device_id=device)
        return qs
