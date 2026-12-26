"""Planning serializers - boards, statuses, labels, tasks and generic links."""
from __future__ import annotations

from rest_framework import serializers

from api.serializers import (
    TagSerializer,
    TaggableSerializerMixin,
    TenantScopedModelSerializer,
    TenantScopedPrimaryKeyRelatedField,
)
from core.models import Tag
from auth_api.people_scope import (
    PeopleField,
    PersonId,
    PersonName,
    keep_hidden,
    people_list,
)
from auth_api.people_scope import current as people_now
from core.hidden_fields import PermissionHiddenFieldsMixin
from .models import (
    Board,
    Milestone,
    PlannedChange,
    PlannedChangeState,
    Task,
    TaskLabel,
    TaskLink,
    TaskStatus,
)


class BoardSerializer(TaggableSerializerMixin, serializers.ModelSerializer):
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    task_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Board
        fields = [
            "id", "name", "slug", "description", "task_count",
            "tags", "tag_ids",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]


class TaskStatusSerializer(TenantScopedModelSerializer):
    class Meta:
        model = TaskStatus
        fields = [
            "id", "board", "name", "semantic_group", "color", "weight",
            "is_default", "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]


class TaskLabelSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaskLabel
        fields = ["id", "name", "color", "weight", "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]


class MilestoneSerializer(TenantScopedModelSerializer):
    task_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Milestone
        fields = [
            "id", "board", "name", "due_date", "color", "weight", "task_count",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]


class TaskAssigneeSerializer(serializers.Serializer):
    """Read-shape for an assignee: enough for an avatar chip."""

    id = serializers.IntegerField(allow_null=True)
    username = serializers.CharField()
    email = serializers.EmailField(allow_blank=True)
    display_name = serializers.CharField()
    avatar = serializers.JSONField(allow_null=True)

    def to_representation(self, obj) -> dict:
        people = people_now()
        return {**people.person(obj, avatar=True),
                "email": obj.email if people.sees(obj.pk) else ""}


class TaskLinkSerializer(TenantScopedModelSerializer):
    class Meta:
        model = TaskLink
        fields = [
            "id", "task", "object_type", "object_id", "note",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def validate_object_type(self, value):
        # Normalise to the "app.model" label the view-permission gate expects;
        # reject anything not in the RBAC registry (same rule as Document).
        from auth_api.object_types import label_for

        label = label_for(value)
        if label is None:
            raise serializers.ValidationError("Unknown object type.")
        return label

    def validate(self, attrs):
        # A link's target is immutable - replace the link, don't retarget it.
        if self.instance is not None:
            for field in ("object_type", "object_id", "task"):
                if field in attrs and attrs[field] != getattr(self.instance, field):
                    raise serializers.ValidationError(
                        {field: "Links cannot be retargeted; delete and re-add."}
                    )
        return attrs


class PlannedChangeSerializer(PermissionHiddenFieldsMixin, TenantScopedModelSerializer):
    """A staged change set. ``payload`` arrives as the *complete* form payload;
    the viewset diffs it against the live object and stores only what differs, so
    ``before``/``display`` are server-computed and never client-asserted.

    ``task`` is optional and may be null in answers: a change stands on its
    own, with ``title``, ``planned_for`` and ``responsible``."""

    task = TenantScopedPrimaryKeyRelatedField(
        queryset=Task.objects.all(), required=False, allow_null=True
    )
    responsible = PeopleField(required=False, allow_null=True)
    effective_date = serializers.DateField(read_only=True)
    stale = serializers.SerializerMethodField()
    task_title = serializers.CharField(source="task.title", read_only=True, default=None)
    board = serializers.UUIDField(source="task.board_id", read_only=True, default=None)
    responsible_detail = serializers.SerializerMethodField()
    applied_by = PersonId(source="applied_by_id")
    applied_by_username = PersonName(source="applied_by")
    created_by = PersonId(source="created_by_id")
    created_by_username = PersonName(source="created_by")
    link = serializers.SerializerMethodField()

    class Meta:
        model = PlannedChange
        fields = [
            "id", "task", "task_title", "board", "title", "responsible",
            "responsible_detail", "kind", "object_type", "object_id",
            "payload", "before", "display", "created_object_id",
            "planned_for", "effective_date", "state", "note", "stale",
            "created_by", "created_by_username",
            "applied_at", "applied_by", "applied_by_username",
            "far_site_id", "link",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "before", "display", "created_object_id", "state", "created_by",
            "applied_at", "applied_by", "far_site_id", "created_at", "updated_at",
        ]

    def get_link(self, obj) -> dict | None:
        """A link between two sites: both sites, and whether the reader may
        accept or withdraw it (``planning.site_links``). Null otherwise."""
        from .site_links import link_info

        request = self.context.get("request")
        user = getattr(request, "user", None)
        return link_info(obj, user) if user is not None else None

    def get_stale(self, obj) -> bool:
        from .planned_changes import is_stale

        return is_stale(obj)

    def update(self, instance, validated_data):
        keep_hidden(instance, validated_data, "responsible")
        return super().update(instance, validated_data)

    def masked_fields(self, obj) -> dict:
        """The people and contacts the change names, as the reader may read
        them. The export reads it too."""
        from .planned_changes import model_for_label

        people = people_now()
        if people.everyone:
            return {}
        model = model_for_label(obj.object_type)
        payload, before = (people.planned(model, v) for v in (obj.payload, obj.before))
        rows = people.displayed(model, obj.display)
        if payload != obj.payload or before != obj.before:
            from .diffing import _display_of

            # All custom fields in one line: said again from what is shown.
            rows = [
                {**r, **{side: _display_of(model, "custom_fields", v.get("custom_fields"))
                         for side, v in (("from", before), ("to", payload)) if r.get(side)}}
                if isinstance(r, dict) and r.get("field") == "custom_fields" else r
                for r in rows]
        return {"payload": payload, "before": before, "display": rows}

    def get_responsible_detail(self, obj) -> dict | None:
        return people_now().person(obj.responsible)

    def validate_object_type(self, value):
        from auth_api.object_types import label_for

        from .planned_changes import ACCESS_NOT_PLANNED, is_access_type

        label = label_for(value)
        if label is None:
            raise serializers.ValidationError("Unknown object type.")
        if is_access_type(label):
            raise serializers.ValidationError(ACCESS_NOT_PLANNED)
        return label

    def validate_responsible(self, value):
        """A member of the active tenant, or nobody."""
        if value is None:
            return value
        from api.views import _get_active_tenant
        from auth_api.people_api import named_members

        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        if tenant is None or not named_members(tenant, request.user).filter(pk=value.pk).exists():
            raise serializers.ValidationError("Not a member of this tenant.")
        return value

    def validate(self, attrs):
        # The target and the kind are immutable: retargeting would move the plan
        # onto an object the caller was never checked against, and an
        # applied/cancelled row is history. Editing a staged change means
        # re-opening the form, which replaces the row. Its task, title, date,
        # responsible person and note may change while it is open.
        if self.instance is not None:
            if self.instance.state != PlannedChangeState.PLANNED:
                raise serializers.ValidationError(
                    "This change is no longer open; it can't be edited."
                )
            for field in ("kind", "object_type", "object_id", "payload"):
                if field in attrs and attrs[field] != getattr(self.instance, field):
                    raise serializers.ValidationError({
                        field: "A planned change can't be retargeted or "
                               "rewritten; delete it and plan again.",
                    })
        return attrs


class TaskSerializer(TenantScopedModelSerializer):
    status_name = serializers.CharField(source="status.name", read_only=True)
    status_color = serializers.CharField(source="status.color", read_only=True)
    status_group = serializers.CharField(
        source="status.semantic_group", read_only=True
    )
    board_name = serializers.CharField(source="board.name", read_only=True)
    milestone_name = serializers.CharField(
        source="milestone.name", read_only=True, default=None
    )
    milestone_due = serializers.DateField(
        source="milestone.due_date", read_only=True, default=None
    )
    assignees = people_list(required=False)
    created_by = PersonId(source="created_by_id")
    assignee_detail = TaskAssigneeSerializer(
        source="assignees", many=True, read_only=True
    )
    assigned_group_name = serializers.CharField(
        source="assigned_group.name", read_only=True, default=None
    )
    label_detail = TaskLabelSerializer(source="labels", many=True, read_only=True)
    links = TaskLinkSerializer(many=True, read_only=True)
    planned_changes = PlannedChangeSerializer(many=True, read_only=True)

    class Meta:
        model = Task
        fields = [
            "id", "board", "board_name", "status", "status_name",
            "status_color", "status_group", "title",
            "description", "priority", "assignees", "assignee_detail",
            "assigned_group", "assigned_group_name",
            "labels", "label_detail", "milestone", "milestone_name",
            "milestone_due", "start_date", "start_time",
            "due_date", "due_time", "weight",
            "links", "planned_changes",
            "created_by", "created_at", "updated_at",
        ]
        read_only_fields = ["created_by", "created_at", "updated_at"]

    def update(self, instance, validated_data):
        keep_hidden(instance, validated_data, "assignees")
        return super().update(instance, validated_data)

    def validate(self, attrs):
        # The status must belong to the task's board - both on create and when
        # either side changes.
        board = attrs.get("board", getattr(self.instance, "board", None))
        status = attrs.get("status", getattr(self.instance, "status", None))
        if board is not None and status is not None and status.board_id != board.id:
            raise serializers.ValidationError(
                {"status": "Status belongs to a different board."}
            )
        milestone = attrs.get("milestone", getattr(self.instance, "milestone", None))
        if (
            board is not None
            and milestone is not None
            and milestone.board_id != board.id
        ):
            raise serializers.ValidationError(
                {"milestone": "Milestone belongs to a different board."}
            )
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        due = attrs.get("due_date", getattr(self.instance, "due_date", None))
        if start and due and due < start:
            raise serializers.ValidationError(
                {"due_date": "Due date is before the start date."}
            )
        for tfield, dval in (("start_time", start), ("due_time", due)):
            tval = attrs.get(tfield, getattr(self.instance, tfield, None))
            if tval and not dval:
                raise serializers.ValidationError(
                    {tfield: "A time needs its date."}
                )
        return attrs


class OverdueTaskSerializer(serializers.ModelSerializer):
    """Read-shape for the overdue warning on an object's page: what the row
    needs and nothing else."""

    board_name = serializers.CharField(source="board.name", read_only=True)
    status_name = serializers.CharField(source="status.name", read_only=True)
    status_color = serializers.CharField(source="status.color", read_only=True)

    class Meta:
        model = Task
        fields = [
            "id", "board", "board_name", "title", "status_name",
            "status_color", "priority", "due_date", "due_time",
        ]
        read_only_fields = fields
