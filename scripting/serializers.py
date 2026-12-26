"""Script API shapes, and the parameter schema a Run dialog is built from."""
from __future__ import annotations

import logging

from django.contrib.auth.models import Group
from rest_framework import serializers

from api.serializers import ObjectPermsSerializerMixin
from auth_api.people_scope import PersonId, PersonName, keep_hidden, people_list
from auth_api.write_modes import MODES, PROPOSE
from core.cadence import Cadence, CadenceError, Retention

from .models import MAX_TIMEOUT, Script, ScriptOutput, ScriptRun

logger = logging.getLogger(__name__)

PARAM_TYPES = ("string", "text", "integer", "decimal", "boolean", "choice", "object")

# What a run executes: the code, and the inputs it gets by default. Changing
# any of them un-approves a trusted script (#317).
EXECUTED_FIELDS = ("source", "language", "params_schema", "schedule_params")
# How much a run's token may do; a higher rank is wider access.
_SCOPE_RANK = {mode: rank for rank, mode in enumerate(MODES)}


def validate_params_schema(value):
    """One flat list of parameter definitions, each with a name and type."""
    if not isinstance(value, list):
        raise serializers.ValidationError("Expected a list of parameters.")
    seen: set[str] = set()
    clean = []
    for i, raw in enumerate(value):
        if not isinstance(raw, dict):
            raise serializers.ValidationError(f"Parameter {i + 1} is not an object.")
        name = str(raw.get("name") or "").strip()
        if not name.isidentifier():
            raise serializers.ValidationError(
                f"Parameter {i + 1}: '{name}' is not a usable name (letters, digits, underscore)."
            )
        if name in seen:
            raise serializers.ValidationError(f"Two parameters are named '{name}'.")
        seen.add(name)
        kind = str(raw.get("type") or "string")
        if kind not in PARAM_TYPES:
            raise serializers.ValidationError(
                f"Parameter '{name}': unknown type '{kind}'. One of {', '.join(PARAM_TYPES)}."
            )
        choices = raw.get("choices") or []
        if kind == "choice" and not choices:
            raise serializers.ValidationError(f"Parameter '{name}': a choice needs its options.")
        clean.append({
            "name": name,
            "label": str(raw.get("label") or name.replace("_", " ").capitalize()),
            "type": kind,
            "required": bool(raw.get("required")),
            "default": raw.get("default"),
            "choices": [str(c) for c in choices],
            "help": str(raw.get("help") or ""),
            "object_type": str(raw.get("object_type") or ""),
        })
    return clean


def coerce_params(schema, values: dict) -> dict:
    """Turn what the Run dialog sent into what the script receives.
    Raises ``serializers.ValidationError`` with per-field messages."""
    values = values or {}
    errors: dict[str, list[str]] = {}
    out: dict = {}
    for spec in schema or []:
        name, kind = spec["name"], spec.get("type", "string")
        raw = values.get(name, spec.get("default"))
        if raw in (None, ""):
            if spec.get("required"):
                errors[name] = ["This parameter is required."]
            else:
                out[name] = spec.get("default")
            continue
        try:
            if kind == "integer":
                out[name] = int(raw)
            elif kind == "decimal":
                out[name] = float(raw)
            elif kind == "boolean":
                out[name] = raw if isinstance(raw, bool) else str(raw).lower() in ("1", "true", "yes")
            elif kind == "choice":
                if str(raw) not in spec.get("choices", []):
                    raise ValueError("not one of the options")
                out[name] = str(raw)
            else:
                out[name] = str(raw)
        except (TypeError, ValueError) as exc:
            errors[name] = [f"Not a valid {kind}: {exc}."]
    if errors:
        raise serializers.ValidationError(errors)
    return out


class ScriptSerializer(ObjectPermsSerializerMixin, serializers.ModelSerializer):
    rbac_extra_actions = ("run", "trust")

    owner_name = PersonName(source="owner")
    owner = PersonId(source="owner_id")
    shared_users = people_list(required=False)
    shared_groups = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Group.objects.all(), required=False
    )
    cadence_label = serializers.SerializerMethodField()
    next_run_at = serializers.SerializerMethodField()
    # Annotated by the viewset (one subquery, not one query per row). The
    # model's own last_run_at belongs to the schedule, so the newest run is
    # reported separately.
    last_run_status = serializers.CharField(source="last_run_state", read_only=True, default=None)
    last_run_time = serializers.DateTimeField(read_only=True, default=None)
    run_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Script
        fields = [
            "id", "name", "slug", "description", "language", "source", "params_schema",
            "token_scope", "timeout_seconds", "trusted", "run_as", "owner", "owner_name",
            "visibility", "shared_users", "shared_groups", "schedule_enabled", "cadence",
            "cadence_label", "next_run_at", "retention", "schedule_params",
            "last_run_at", "last_run_time", "last_run_status", "run_count", "enabled",
            "permissions",
            "created_at", "updated_at",
        ]
        read_only_fields = ["owner", "last_run_at", "created_at", "updated_at", "trusted"]
        # The code is stored exactly as sent; DRF would trim its last newline.
        extra_kwargs = {"source": {"trim_whitespace": False}}

    def get_cadence_label(self, obj) -> str:
        if not obj.schedule_enabled:
            return ""
        try:
            return Cadence.from_dict(obj.cadence).label
        except CadenceError:
            return ""

    def get_next_run_at(self, obj):
        if not (obj.schedule_enabled and obj.enabled):
            return None
        from .schedules import next_run

        try:
            return next_run(obj)
        except CadenceError:
            return None

    def validate_params_schema(self, value):
        return validate_params_schema(value)

    def validate_timeout_seconds(self, value):
        if not 5 <= int(value) <= MAX_TIMEOUT:
            raise serializers.ValidationError(f"Between 5 and {MAX_TIMEOUT} seconds.")
        return value

    def validate_cadence(self, value):
        if not value:
            return {}
        try:
            return Cadence.from_dict(value).to_dict()
        except CadenceError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_retention(self, value):
        try:
            return Retention.from_dict(value).to_dict()
        except CadenceError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate(self, attrs):
        instance = self.instance
        visibility = attrs.get("visibility", getattr(instance, "visibility", "owner"))
        schedule_on = attrs.get(
            "schedule_enabled", getattr(instance, "schedule_enabled", False)
        )
        if schedule_on:
            cadence = attrs.get("cadence", getattr(instance, "cadence", {}) or {})
            if not cadence:
                raise serializers.ValidationError(
                    {"cadence": ["A scheduled script needs a cadence."]}
                )
        # Publishing to the whole tenant is its own permission.
        request = self.context.get("request")
        if visibility == "global" and request is not None:
            from auth_api.permissions import user_has_perm

            was_global = getattr(instance, "visibility", "") == "global"
            if not was_global and not user_has_perm(request.user, "scripts.publish"):
                raise serializers.ValidationError(
                    {"visibility": ["You cannot publish a script to everyone."]}
                )
        if attrs.get("token_scope") == PROPOSE and (
                instance is not None and instance.trusted):
            raise serializers.ValidationError({"token_scope": [
                "A trusted script reaches the database directly, so it can't be kept to "
                "proposing. Withdraw its trust first."]})
        if request is not None:
            self._check_share_targets(attrs, request)
            if instance is not None:
                self._check_execution_rights(attrs, request)
        return attrs

    def _changed_code_fields(self, attrs) -> list[str]:
        """The fields of this write that change what the script executes."""
        instance = self.instance
        changed = []
        for field in EXECUTED_FIELDS:
            if field not in attrs:
                continue
            current = getattr(instance, field)
            if field == "params_schema":
                try:
                    current = validate_params_schema(current or [])
                except serializers.ValidationError:
                    pass
            if attrs[field] != current:
                changed.append(field)
        return changed

    def _check_execution_rights(self, attrs, request):
        """Trust approves specific code, and running as the owner (which a
        schedule always does) lends the owner's identity to it (#317).

        - Changing what runs clears ``trusted`` unless the editor holds
          ``trust`` on this script.
        - Choosing ``run_as=owner`` or switching a schedule on needs the
          owner or a holder of ``trust``.
        - While the script runs as its owner, only they may change what it
          executes or widen its ``token_scope``. Stepping down to the caller,
          or to read only, stays open to any editor.
        """
        from auth_api import rbac

        instance = self.instance
        user = request.user
        holds_trust = None

        def trust_holder() -> bool:
            nonlocal holds_trust
            if holds_trust is None:
                holds_trust = rbac.can_act_on(user, instance.tenant, "script", "trust", instance)
            return holds_trust

        def privileged() -> bool:
            return (instance.owner_id is not None and instance.owner_id == user.pk) or (
                trust_holder()
            )

        errors: dict[str, list[str]] = {}
        if attrs.get("run_as") == "owner" and instance.run_as != "owner" and not privileged():
            errors["run_as"] = ["Only the owner or someone with trust can run it as the owner."]
        if attrs.get("schedule_enabled") and not instance.schedule_enabled and not privileged():
            errors["schedule_enabled"] = [
                "A schedule runs as the owner. Only the owner or someone with trust can turn "
                "it on."
            ]
        changed = self._changed_code_fields(attrs)
        lends_owner = attrs.get("run_as", instance.run_as) == "owner" or attrs.get(
            "schedule_enabled", instance.schedule_enabled
        )
        widens = _SCOPE_RANK.get(attrs.get("token_scope"), -1) > _SCOPE_RANK.get(
            instance.token_scope, 0
        )
        if widens and lends_owner and not privileged():
            errors["token_scope"] = [
                "This script runs as its owner. Only the owner or someone with trust "
                "can widen its API access."
            ]
        if changed and lends_owner and not privileged():
            for field in changed:
                errors[field] = [
                    "This script runs as its owner. Only the owner or someone with trust "
                    "can change what it runs."
                ]
        if errors:
            raise serializers.ValidationError(errors)
        self._clears_trust = bool(changed) and instance.trusted and not trust_holder()

    def update(self, instance, validated_data):
        if getattr(self, "_clears_trust", False):
            validated_data["trusted"] = False
            logger.info(
                "script %s: trusted cleared by an edit from %s", instance.pk,
                getattr(self.context.get("request"), "user", None),
            )
        keep_hidden(instance, validated_data, "shared_users")
        return super().update(instance, validated_data)

    def _check_share_targets(self, attrs, request):
        """Sharing names people and groups of the script's tenant - the ones
        its pickers list. Someone already on the list stays even if they have
        since left; nobody new comes from outside."""
        from api.views import _get_active_tenant
        from auth_api.people_api import tenant_groups, tenant_members

        tenant = getattr(self.instance, "tenant", None) or _get_active_tenant(request)
        if tenant is None:
            return
        user = request.user
        errors = {}
        for field, allowed in (
            ("shared_users", lambda ids: tenant_members(tenant, user).filter(pk__in=ids)),
            ("shared_groups", lambda ids: tenant_groups(tenant, user).filter(pk__in=ids)),
        ):
            if field not in attrs:
                continue
            wanted = {o.pk for o in attrs[field]}
            if self.instance is not None:
                wanted -= set(getattr(self.instance, field).values_list("pk", flat=True))
            if wanted and wanted - set(allowed(wanted).values_list("pk", flat=True)):
                errors[field] = ["Share only with people and groups of this tenant."]
        if errors:
            raise serializers.ValidationError(errors)


class ScriptOutputSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScriptOutput
        fields = ["id", "name", "content_type", "size", "created_at"]
        read_only_fields = fields


class ScriptRunSerializer(serializers.ModelSerializer):
    script_name = serializers.CharField(source="script.name", read_only=True)
    started_by_name = PersonName(source="started_by")
    run_as_name = PersonName(source="run_as_user")
    outputs = ScriptOutputSerializer(many=True, read_only=True)
    duration_seconds = serializers.FloatField(read_only=True)

    class Meta:
        model = ScriptRun
        fields = [
            "id", "script", "script_name", "status", "params", "exit_code", "error",
            "scheduled", "trusted", "started_by_name", "run_as_name", "rq_job_id",
            "started_at", "finished_at", "duration_seconds", "truncated", "outputs",
            "created_at",
        ]
        read_only_fields = fields


class ScriptRunDetailSerializer(ScriptRunSerializer):
    """The run page: everything above plus the log and the code that ran."""

    #: The change set it proposed, when it only proposes.
    change_set = serializers.SerializerMethodField()

    def get_change_set(self, obj) -> dict | None:
        from planning.models import ChangeSet

        cs = ChangeSet.objects.filter(proposer_key=f"run:{obj.pk}").order_by(
            "-created_at").first()
        return cs and {"id": str(cs.pk), "name": cs.name}

    class Meta(ScriptRunSerializer.Meta):
        fields = [*ScriptRunSerializer.Meta.fields, "log", "source", "change_set"]
        read_only_fields = fields
