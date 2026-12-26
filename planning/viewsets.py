"""Planning API - boards, statuses, labels, tasks, links.

Everything is tenant-scoped + RBAC-gated through :class:`TenantScopedViewSet`.
TaskLink writes are additionally gated on *view access to the target object*
(the Document rule): a link is attacker-set ``object_type``+``object_id`` until
proven otherwise, so creation runs the exact row through the caller's RBAC and
retargeting is rejected outright.
"""
from __future__ import annotations

import time
import uuid

from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch, ProtectedError, Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import permissions
from rest_framework import status as drf_status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from api.views import _get_active_tenant
from api.viewsets import TenantScopedViewSet
from auth_api import rbac
from auth_api.people_scope import current as people_now
from core.tags import TAGS

from .models import (
    Board,
    Milestone,
    PlannedChange,
    PlannedChangeKind,
    PlannedChangeState,
    Task,
    TaskLabel,
    TaskLink,
    TaskOverdueDismissal,
    TaskStatus,
    seed_default_statuses,
    task_due_key,
)
from .serializers import (
    BoardSerializer,
    MilestoneSerializer,
    OverdueTaskSerializer,
    PlannedChangeSerializer,
    TaskLabelSerializer,
    TaskLinkSerializer,
    TaskSerializer,
    TaskStatusSerializer,
)


class BoardViewSet(TenantScopedViewSet):
    queryset = Board.objects.all().order_by("name")
    serializer_class = BoardSerializer

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .prefetch_related(TAGS)
            .annotate(task_count=Count("tasks"))
        )

    def perform_create(self, serializer):
        super().perform_create(serializer)
        board = serializer.instance
        board.created_by = self.request.user
        board.save(update_fields=["created_by"])
        # Columns the user flagged "is_default" become the template for new
        # boards (deduplicated by name, keeping the lightest). Without any,
        # fall back to the required bootstrap four so a fresh board is
        # immediately usable. Never demo data.
        templates = TaskStatus.objects.filter(
            tenant=board.tenant, is_default=True
        ).order_by("weight", "name")
        seen: set[str] = set()
        copied = False
        for t in templates:
            key = t.name.strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            TaskStatus.objects.create(
                tenant=board.tenant, board=board, name=t.name,
                semantic_group=t.semantic_group, color=t.color,
                weight=t.weight, is_default=False,
            )
            copied = True
        if not copied:
            seed_default_statuses(board)


class TaskStatusViewSet(TenantScopedViewSet):
    queryset = TaskStatus.objects.select_related("board").order_by("weight", "name")
    serializer_class = TaskStatusSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        board = self.request.query_params.get("board")
        if board:
            qs = qs.filter(board_id=board)
        return qs

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        board = serializer.validated_data.get("board")
        if board is None or board.tenant_id != tenant.id:
            raise ValidationError({"board": "Board is not in this tenant."})
        serializer.save(tenant=tenant)

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError:
            raise ValidationError(
                {"detail": "This status still has tasks - move them first."}
            ) from None


class MilestoneViewSet(TenantScopedViewSet):
    queryset = Milestone.objects.select_related("board").order_by(
        "weight", "due_date", "name"
    )
    serializer_class = MilestoneSerializer

    def get_queryset(self):
        qs = super().get_queryset().annotate(task_count=Count("tasks"))
        board = self.request.query_params.get("board")
        if board:
            qs = qs.filter(board_id=board)
        return qs

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        board = serializer.validated_data.get("board")
        if board is None or board.tenant_id != tenant.id:
            raise ValidationError({"board": "Board is not in this tenant."})
        serializer.save(tenant=tenant)


class TaskLabelViewSet(TenantScopedViewSet):
    queryset = TaskLabel.objects.all().order_by("weight", "name")
    serializer_class = TaskLabelSerializer


#: Status semantics that mean "no longer open", whatever a board calls them.
CLOSED_GROUPS = ("completed", "cancelled")

OBJECT_TYPE_PARAM = OpenApiParameter(
    "object_type", OpenApiTypes.STR, OpenApiParameter.QUERY,
    description="With object_id: only tasks linked to this object "
    "(RBAC slug or app label, e.g. device or api.device).",
)
OBJECT_ID_PARAM = OpenApiParameter(
    "object_id", OpenApiTypes.UUID, OpenApiParameter.QUERY,
    description="With object_type: the linked object's id.",
)


def _mine_q(user) -> Q:
    """Tasks that are this user's work: assigned to them, or queued on one of
    their groups with nobody picked yet - the dashboard's "assignee=me"."""
    return Q(assignees=user) | Q(
        assigned_group__in=user.groups.all(), assignees__isnull=True
    )


def _local_now():
    return timezone.localtime()


def _overdue_q() -> Q:
    """Past due in the deployment's time zone. A date-only task is due at the
    end of its day; a task with a time is due at that time."""
    now = _local_now()
    today = now.date()
    return Q(due_date__lt=today) | Q(
        due_date=today, due_time__isnull=False, due_time__lte=now.time()
    )


@extend_schema_view(list=extend_schema(parameters=[OBJECT_TYPE_PARAM, OBJECT_ID_PARAM]))
class TaskViewSet(TenantScopedViewSet):
    queryset = (
        Task.objects.select_related("board", "status", "milestone", "assigned_group")
        .prefetch_related("assignees__profile", "labels")
        .order_by("weight", "created_at")
    )
    serializer_class = TaskSerializer
    rbac_action_map = {"overdue": "view", "dismiss_overdue": "view"}

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("board"):
            qs = qs.filter(board_id=p["board"])
        if p.get("status"):
            qs = qs.filter(status_id=p["status"])
        if p.get("object_type") or p.get("object_id"):
            # Reverse lookup: the tasks linked to one object - the Tasks tab on
            # every object page. Both halves required; anything malformed is an
            # empty list, never the whole board.
            from auth_api.object_types import label_for

            label = label_for(p.get("object_type") or "")
            try:
                oid = uuid.UUID(str(p.get("object_id") or ""))
            except ValueError:
                oid = None
            # No early return: the filters below still read their params, or
            # the strict query check refuses them as unknown (#553).
            if label is None or oid is None:
                qs = qs.none()
            else:
                qs = qs.filter(links__object_type=label, links__object_id=oid)
        if p.get("assignee"):
            # "me" so a dashboard widget needs no user id - and no user.view.
            # "My work" includes the team queue: tasks assigned to one of my
            # groups that nobody has picked up yet.
            if p["assignee"] == "me":
                qs = qs.filter(_mine_q(self.request.user))
            else:
                qs = (qs.filter(assignees__id=p["assignee"])
                      if people_now().sees(p["assignee"]) else qs.none())
        if p.get("open") == "1":
            # Open = the status row's semantics, not its name: "Completed" and
            # "Cancelled" count as closed whatever a board renamed them to.
            qs = qs.exclude(status__semantic_group__in=CLOSED_GROUPS)
        if p.get("label"):
            qs = qs.filter(labels__id=p["label"])
        if p.get("milestone"):
            qs = qs.filter(milestone_id=p["milestone"])
        if p.get("q"):
            qs = qs.filter(
                Q(title__icontains=p["q"]) | Q(description__icontains=p["q"])
            )
        # A task shows only the links and plans on objects the caller may
        # view; the task itself is tenant-wide.
        from audit.api import scope_generic_links

        tenant = _get_active_tenant(self.request)
        links = scope_generic_links(self.request, TaskLink.objects.filter(tenant=tenant))
        plans = scope_generic_links(
            self.request, PlannedChange.objects.filter(tenant=tenant), keep_unlinked=True
        )
        return qs.distinct().prefetch_related(
            Prefetch("links", queryset=links), Prefetch("planned_changes", queryset=plans)
        )

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        board = serializer.validated_data.get("board")
        if board is None or board.tenant_id != tenant.id:
            raise ValidationError({"board": "Board is not in this tenant."})
        serializer.save(tenant=tenant, created_by=self.request.user)
        self._notify_assignment_changes(serializer.instance, set(), None)

    @extend_schema(
        parameters=[OBJECT_TYPE_PARAM, OBJECT_ID_PARAM],
        responses=OverdueTaskSerializer(many=True),
        description="Open tasks past their due moment that are the caller's "
        "work (assignee, or an unclaimed task queued on one of their groups), "
        "minus those the caller dismissed at the current due moment. "
        "Not paginated.",
    )
    @action(detail=False, methods=["get"], url_path="overdue")
    def overdue(self, request):
        """The overdue warning on an object's page - decided here, per caller.

        Scoping is the list's (tenant + task view grant + the object filter);
        "for me" is the session user, never a client-sent id."""
        qs = (
            self.get_queryset()
            .exclude(status__semantic_group__in=CLOSED_GROUPS)
            .filter(_overdue_q())
            .filter(_mine_q(request.user))
            .distinct()
            .order_by("due_date", "due_time", "title")
        )
        tasks = list(qs)
        hidden = dict(
            TaskOverdueDismissal.objects.filter(
                user=request.user, task__in=tasks
            ).values_list("task_id", "due_key")
        )
        rows = [t for t in tasks if hidden.get(t.pk) != task_due_key(t)]
        return Response(OverdueTaskSerializer(rows, many=True).data)

    @extend_schema(
        request=None,
        responses={
            204: OpenApiResponse(description="Dismissed for this due moment."),
            403: OpenApiResponse(description="Not one of your tasks."),
        },
        description="Hide this task's overdue warning for the caller until "
        "its due date or time changes.",
    )
    @action(detail=True, methods=["post"], url_path="dismiss-overdue")
    def dismiss_overdue(self, request, pk=None):
        task = self.get_object()
        mine = Task.objects.filter(pk=task.pk).filter(_mine_q(request.user))
        if not mine.exists():
            raise PermissionDenied("Only the task's assignees can dismiss this.")
        key = task_due_key(task)
        if not key:
            raise ValidationError({"due_date": "This task has no due date."})
        TaskOverdueDismissal.objects.update_or_create(
            user=request.user, task=task, defaults={"due_key": key}
        )
        return Response(status=drf_status.HTTP_204_NO_CONTENT)

    @extend_schema(
        parameters=[OpenApiParameter(
            "keep_changes", OpenApiTypes.BOOL, OpenApiParameter.QUERY,
            description="Required when the task has open planned changes: "
            "true keeps them without the task, false deletes them with it.",
        )],
        responses={
            204: OpenApiResponse(description="Deleted."),
            409: OpenApiResponse(description="Open planned changes: say whether to keep them."),
        },
    )
    def destroy(self, request, *args, **kwargs):
        """Delete a task. Its open planned changes are not deleted silently:
        ``?keep_changes=true`` keeps them on their own, ``false`` deletes them
        with it; without the parameter the answer is 409 with their count."""
        task = self.get_object()
        open_changes = PlannedChange.objects.filter(
            task=task, state=PlannedChangeState.PLANNED
        )
        n = open_changes.count()
        raw = (request.query_params.get("keep_changes") or "").lower()
        if n and raw not in ("true", "1", "false", "0"):
            return Response(
                {"detail": "This task has open planned changes.", "open_changes": n},
                status=drf_status.HTTP_409_CONFLICT,
            )
        with transaction.atomic():
            if n and raw in ("true", "1"):
                # Kept changes stand on their own: the task's title and date
                # move onto them where they have none.
                for pc in open_changes.select_related("task"):
                    pc.title = pc.title or task.title[:120]
                    pc.planned_for = pc.planned_for or task.due_date
                    pc.task = None
                    pc.save(update_fields=["title", "planned_for", "task", "updated_at"])
            self.perform_destroy(task)
        return Response(status=drf_status.HTTP_204_NO_CONTENT)

    def perform_update(self, serializer):
        before_users = set(serializer.instance.assignees.values_list("pk", flat=True))
        before_group = serializer.instance.assigned_group_id
        super().perform_update(serializer)
        self._notify_assignment_changes(
            serializer.instance, before_users, before_group
        )

    def _notify_assignment_changes(self, task, before_users, before_group):
        """Personal emails for what this write changed: users newly put on the
        task, and a team the task was newly queued on."""
        from . import notifications

        actor_id = self.request.user.pk
        added = set(task.assignees.values_list("pk", flat=True)) - before_users
        if added:
            notifications.enqueue(
                notifications.send_assigned, str(task.pk), sorted(added), actor_id
            )
        if task.assigned_group_id and task.assigned_group_id != before_group:
            notifications.enqueue(
                notifications.send_queued,
                str(task.pk), task.assigned_group_id, actor_id,
            )


def _check_current_target(request, instance):
    """A write on a link or plan re-checks the object it names: the caller
    must still be able to view it. A planned create names none yet."""
    from audit.api import _can_view_object

    if instance.object_id is None:
        return
    if not _can_view_object(request, instance.object_type, str(instance.object_id)):
        raise NotFound("Not found.")


class TaskLinkViewSet(TenantScopedViewSet):
    queryset = TaskLink.objects.select_related("task").order_by("created_at")
    serializer_class = TaskLinkSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("task"):
            qs = qs.filter(task_id=p["task"])
        # Reverse lookup: "which tasks reference this object?" - powers
        # related-tasks panels on inventory detail pages.
        if p.get("object_type") and p.get("object_id"):
            from auth_api.object_types import label_for

            label = label_for(p["object_type"])
            if label is None:
                return qs.none()
            qs = qs.filter(object_type=label, object_id=p["object_id"])
        # Only links to objects the caller may view, row- and site-scoped
        # whatever the separation setting.
        from audit.api import scope_generic_links

        return scope_generic_links(self.request, qs)

    def perform_update(self, serializer):
        inst = serializer.instance
        _check_current_target(self.request, inst)
        new_type = serializer.validated_data.get("object_type", inst.object_type)
        new_id = serializer.validated_data.get("object_id", inst.object_id)
        if str(new_type) != str(inst.object_type) or str(new_id) != str(inst.object_id):
            raise PermissionDenied("A link can't be moved to another object.")
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        _check_current_target(self.request, instance)
        super().perform_destroy(instance)

    def perform_create(self, serializer):
        # Only link objects the caller can actually view (fails closed).
        from audit.api import _can_view_object, _object_site_id

        tenant = self._tenant_or_403()
        task = serializer.validated_data.get("task")
        if task is None or task.tenant_id != tenant.id:
            raise ValidationError({"task": "Task is not in this tenant."})
        otype = serializer.validated_data.get("object_type")
        oid = serializer.validated_data.get("object_id")
        if not _can_view_object(self.request, otype, str(oid)):
            raise PermissionDenied(
                "You can't link an object you can't view."
            )
        serializer.save(
            tenant=tenant, object_site_id=_object_site_id(otype, str(oid))
        )


class PlannedChangeViewSet(TenantScopedViewSet):
    """Planned field changes on inventory objects, in a task or on their own.

    Staging requires **add** on planned changes and **view** on the target;
    applying requires **change** on both. A grant on planned changes limited
    to sites reaches the changes at those sites (``planning.access``).
    Nothing here schedules or auto-applies.
    """

    queryset = PlannedChange.objects.select_related(
        "task", "responsible", "created_by", "applied_by"
    ).order_by("planned_for", "created_at")
    serializer_class = PlannedChangeSerializer
    rbac_action_map = {
        "apply": "change", "cancel": "change", "map": "view", "apply_many": "change",
        "link": "add", "accept": "change", "reject": "change",
    }

    def get_queryset(self):
        from . import access

        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("task"):
            qs = qs.filter(task_id=p["task"])
        if p.get("no_task") in ("1", "true"):
            qs = qs.filter(task__isnull=True)
        if p.get("responsible"):
            if p["responsible"] == "me":
                qs = qs.filter(responsible=self.request.user)
            else:
                qs = (qs.filter(responsible_id=p["responsible"])
                      if people_now().sees(p["responsible"]) else qs.none())
        if p.get("state"):
            qs = qs.filter(state=p["state"])
        # Reverse lookup: "what's planned for this object?"
        if p.get("object_type") and p.get("object_id"):
            from auth_api.object_types import label_for

            label = label_for(p["object_type"])
            if label is None:
                return qs.none()
            qs = qs.filter(object_type=label, object_id=p["object_id"])
        tenant = _get_active_tenant(self.request)
        if tenant is not None:
            qs = access.fence(qs, self.request.user, tenant, "view")
        # Only plans on objects the caller may view, row- and site-scoped
        # whatever the separation setting. A planned create names no object
        # yet and stays with its task.
        from audit.api import scope_generic_links

        return scope_generic_links(self.request, qs, keep_unlinked=True)

    def _check_site(self, instance, action):
        from . import access

        access.check_site(
            self.request.user, self._tenant_or_403(), instance.object_site_id, action
        )

    def _check_task(self, task, tenant):
        """A task named on a change: in this tenant, and one the caller sees."""
        if task is None:
            return
        if task.tenant_id != tenant.id or not rbac.restrict_queryset(
            Task.objects.filter(pk=task.pk), self.request.user, tenant, "task", "view"
        ).exists():
            raise ValidationError({"task": "Task is not in this tenant."})

    def perform_update(self, serializer):
        inst = serializer.instance
        _check_current_target(self.request, inst)
        self._check_site(inst, "change")
        new_type = serializer.validated_data.get("object_type", inst.object_type)
        new_id = serializer.validated_data.get("object_id", inst.object_id)
        if str(new_type) != str(inst.object_type) or str(new_id) != str(inst.object_id):
            raise PermissionDenied("A planned change can't be moved to another object.")
        tenant = self._tenant_or_403()
        before_task = inst.task_id
        before_resp = inst.responsible_id
        if "task" in serializer.validated_data:
            self._check_task(serializer.validated_data["task"], tenant)
        super().perform_update(serializer)
        pc = serializer.instance
        if pc.task_id and pc.task_id != before_task and pc.object_id:
            TaskLink.objects.get_or_create(
                task=pc.task, object_type=pc.object_type, object_id=pc.object_id,
                defaults={"tenant": tenant, "object_site_id": pc.object_site_id},
            )
        if pc.responsible_id and pc.responsible_id != before_resp:
            self._tell_responsible(pc)

    def _tell_responsible(self, pc):
        from . import notifications

        if pc.responsible_id and pc.responsible_id != self.request.user.pk:
            notifications.enqueue(
                notifications.send_change_responsible, str(pc.pk), self.request.user.pk
            )

    def perform_create(self, serializer):
        """Stage a change set from a submitted form payload.

        The payload is the form's *complete* write body. We validate it through
        the target's own serializer - so a plan is held to the same rules a real
        write would be - then keep only the keys that actually differ.
        """
        from audit.api import _can_view_object, _object_site_id

        from . import access
        from .diffing import (
            describe_create,
            diff_update,
            left_out_rows,
            strip_secrets,
            validate_payload,
        )
        from .planned_changes import model_for_label

        tenant = self._tenant_or_403()
        data = serializer.validated_data
        task = data.get("task")
        self._check_task(task, tenant)

        otype = data.get("object_type")
        if str(otype or "").lower() == "blueprints.blueprintdeployment":
            # Staged only through POST /api/blueprints/<id>/stage/.
            raise ValidationError(
                {"object_type": "Stage a blueprint deployment from the blueprint."})
        model = model_for_label(otype)
        if model is None:
            raise ValidationError({"object_type": "Unknown object type."})
        payload = data.get("payload")
        if not isinstance(payload, dict) or not payload:
            raise ValidationError({"payload": "Provide the form's field values."})

        kind = data.get("kind") or PlannedChangeKind.UPDATE
        if kind == PlannedChangeKind.UPGRADE:
            # Staged only through POST /api/blueprint-deployments/<id>/stage-upgrade/.
            raise ValidationError({"kind": "Stage an upgrade from the deployment."})
        if kind == PlannedChangeKind.DELETE:
            raise ValidationError({"kind": "A delete is planned in a change set."})
        if kind == PlannedChangeKind.CREATE:
            validate_payload(model, payload, request=self.request)
            site_id = access.site_of_new(model, payload, self.request, tenant)
            # Validated in full, stored without secrets - a plan is readable by
            # everyone who can see it.
            full, payload = payload, strip_secrets(model, payload)
            if not payload:
                raise ValidationError(
                    {"payload": "Nothing here can be planned."}
                )
            changed, before = payload, {}
            display = describe_create(model, payload) + left_out_rows(model, full, payload)
        else:
            oid = data.get("object_id")
            if oid is None:
                raise ValidationError(
                    {"object_id": "An edit needs the object it edits."}
                )
            # Planning requires view on the object; the gate that matters is
            # on the apply.
            if not _can_view_object(self.request, otype, str(oid)):
                raise PermissionDenied(
                    "You can't plan a change on an object you can't view."
                )
            obj = model._default_manager.filter(pk=oid).first()
            if obj is None:
                raise ValidationError(
                    {"object_id": "That object no longer exists."}
                )
            validate_payload(model, payload, instance=obj,
                             request=self.request)
            full, payload = payload, strip_secrets(model, payload)
            changed, before, display = diff_update(obj, payload)
            if not changed:
                raise ValidationError(
                    {"payload": "Nothing changed - no plan was recorded."}
                )
            display += left_out_rows(model, full, payload)
            site_id = _object_site_id(otype, str(oid))
        access.check_site(self.request.user, tenant, site_id, "add")

        with transaction.atomic():
            serializer.save(
                tenant=tenant,
                created_by=self.request.user,
                object_site_id=site_id,
                payload=changed,
                before=before,
                display=display,
            )
            if kind != PlannedChangeKind.CREATE and task is not None:
                # Keep the sheet's two panels honest: an object a task plans a
                # change on is, by definition, an object the task touches.
                TaskLink.objects.get_or_create(
                    task=task, object_type=otype,
                    object_id=data.get("object_id"),
                    defaults={"tenant": tenant, "object_site_id": site_id},
                )
        self._tell_responsible(serializer.instance)

    def perform_destroy(self, instance):
        _check_current_target(self.request, instance)
        self._check_site(instance, "delete")
        if instance.state != PlannedChangeState.PLANNED:
            raise ValidationError(
                "Applied and cancelled changes are history - they can't be "
                "deleted."
            )
        instance.delete()

    def _apply_one(self, pc, force, **rules):
        from . import site_links
        from .planned_changes import apply_change

        if site_links.is_link(pc):
            # Applying a link between sites is accepting it: the far site's
            # checks, not the near site's.
            site_links.accept(pc, self.request)
            return
        self._check_site(pc, "change")
        apply_change(pc, self.request, force=force, **rules)

    @extend_schema(
        request=OpenApiTypes.OBJECT,
        responses=PlannedChangeSerializer,
        description="Propose a cable to another site: the cable's write fields "
        "(``a``, ``b``, ``label``, ``type``, ``status_id``, ``length``, "
        "``length_unit``, ``color``, ``description``, ``tag_ids``, "
        "``custom_fields``) plus optional ``title``, ``planned_for``, "
        "``note``, ``responsible`` and ``task``. Nothing is written until "
        "the other site accepts.",
    )
    @action(detail=False, methods=["post"], url_path="link")
    def link(self, request):
        from . import site_links
        from .site_links import PAYLOAD_KEYS

        tenant = self._tenant_or_403()
        body = request.data if isinstance(request.data, dict) else {}
        meta = PlannedChangeSerializer(
            data={
                "object_type": site_links.LINK_TYPE,
                "kind": PlannedChangeKind.CREATE,
                "payload": {"a": body.get("a")},
                **{k: body[k] for k in ("task", "title", "planned_for", "note",
                                        "responsible") if k in body},
            },
            context=self.get_serializer_context(),
        )
        meta.is_valid(raise_exception=True)
        data = {k: body[k] for k in PAYLOAD_KEYS if k in body}
        data.update({k: meta.validated_data.get(k) for k in (
            "task", "title", "planned_for", "note", "responsible")})
        self._check_task(data.get("task"), tenant)
        pc = site_links.propose(request, tenant, data)
        site_links._tell(site_links.told_proposed, pc, request.user)
        self._tell_responsible(pc)
        return Response(self.get_serializer(pc).data, status=drf_status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="accept")
    def accept(self, request, pk=None):
        """Accept a link between sites: the cable is written now."""
        from . import site_links

        pc = site_links.accept(self.get_object(), request)
        return Response(self.get_serializer(pc).data)

    @extend_schema(request=OpenApiTypes.OBJECT, responses=PlannedChangeSerializer)
    @action(detail=True, methods=["post"], url_path="reject")
    def reject(self, request, pk=None):
        """Reject a link between sites. ``{reason}`` is required."""
        from . import site_links

        reason = (request.data or {}).get("reason") if isinstance(request.data, dict) else ""
        pc = site_links.reject(self.get_object(), request, str(reason or ""))
        return Response(self.get_serializer(pc).data)

    @action(detail=True, methods=["post"], url_path="apply")
    def apply(self, request, pk=None):
        """Write the planned value into Danbyte's record.

        409 when the live value moved since the plan was written; repeat with
        ``{"force": true}`` to overwrite anyway.

        409 with ``code`` ``rule_blocked`` when a compliance rule set to block
        would newly fail; ``{"past_rule": "<reason>"}`` goes past it with
        ``override_block`` on compliance rules. With ``{"check": true}`` any rule
        that would newly fail answers 409 ``would_fail`` first, and ``rules``
        lists them; nothing is written."""
        from compliance import whatif

        from .planned_changes import StaleValue

        pc = self.get_object()
        try:
            self._apply_one(pc, bool(request.data.get("force")),
                            check=bool(request.data.get("check")),
                            past_rule=request.data.get("past_rule") or "")
        except whatif.WouldFail as exc:
            blocked = isinstance(exc, whatif.Blocked)
            return Response(
                {
                    "detail": ("Nothing was applied. " + whatif.summary(
                        pc.tenant, request.user, exc.found, exc.new)) if blocked
                    else str(exc),
                    "code": "rule_blocked" if blocked else "would_fail",
                    "rules": {**whatif.read(pc.tenant, request.user, exc.found, exc.new),
                              "may_override": whatif.may_override(request.user, pc.tenant)},
                },
                status=drf_status.HTTP_409_CONFLICT,
            )
        except StaleValue as stale:
            return Response(
                {
                    "detail": str(stale),
                    "stale": True,
                    "stale_fields": stale.keys,
                    "current_display": stale.live_display,
                },
                status=drf_status.HTTP_409_CONFLICT,
            )
        pc.refresh_from_db()
        return Response(self.get_serializer(pc).data)

    @extend_schema(
        request=OpenApiTypes.OBJECT,
        responses=OpenApiTypes.OBJECT,
        description="Apply several planned changes. ``{ids, preview?, force?}``: "
        "with ``preview`` nothing is written and each row says whether it "
        "would apply; otherwise each change is applied on its own through "
        "the same checks as one apply, and each result is reported.",
    )
    @action(detail=False, methods=["post"], url_path="apply-many")
    def apply_many(self, request):
        from audit.api import _can_act_on_object
        from compliance import whatif

        from . import access
        from .planned_changes import StaleValue, is_stale

        ids = request.data.get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > 200:
            raise ValidationError({"ids": "Between 1 and 200 ids."})
        try:
            wanted = [str(uuid.UUID(str(i))) for i in ids]
        except ValueError:
            raise ValidationError({"ids": "Not a list of ids."}) from None
        preview = bool(request.data.get("preview"))
        force = bool(request.data.get("force"))
        tenant = self._tenant_or_403()
        found = {str(pc.pk): pc for pc in self.get_queryset().filter(pk__in=wanted)}
        out = []
        # A preview tries each change on the compliance rules, for as long as
        # somebody can be expected to look at a dialog loading.
        rules = whatif.rules_for(tenant) if preview else []
        until = time.monotonic() + 8
        for pid in dict.fromkeys(wanted):
            pc = found.get(pid)
            if pc is None:
                out.append({"id": pid, "ok": False, "error": "Not found."})
                continue
            row = {"id": pid, "label": pc.label, "object_type": pc.object_type,
                   "object_id": str(pc.object_id) if pc.object_id else None,
                   "display": pc.display}
            if preview:
                from . import site_links

                problem = ""
                if site_links.is_link(pc):
                    problem = site_links.accept_problem(pc, request)
                elif pc.object_type == "blueprints.blueprintdeployment":
                    from blueprints import staging

                    problem = staging.apply_problem(pc, request)
                elif pc.state != PlannedChangeState.PLANNED:
                    problem = "No longer open."
                elif pc.kind == PlannedChangeKind.UPDATE and not _can_act_on_object(
                    request, pc.object_type, str(pc.object_id), "change"
                ):
                    problem = "You may not change this object."
                elif pc.kind == PlannedChangeKind.CREATE and not rbac.has_action(
                    request.user, tenant, pc.object_type.split(".")[-1], "add"
                ):
                    problem = "You may not add this object."
                else:
                    try:
                        access.check_site(request.user, tenant, pc.object_site_id, "change")
                    except PermissionDenied as e:
                        problem = str(e.detail)
                row.update(ok=not problem, error=problem, stale=is_stale(pc))
                if rules and not problem:
                    row["rules"] = self._rules_of(pc, rules, until)
                out.append(row)
                continue
            try:
                with transaction.atomic():
                    self._apply_one(pc, force)
                row.update(ok=True, error="")
            except StaleValue:
                row.update(ok=False, stale=True,
                           error="Changed since it was planned.")
            except whatif.Blocked as exc:
                row.update(ok=False, error=whatif.summary(
                    tenant, request.user, exc.found, exc.new))
            except (ValidationError, PermissionDenied) as e:
                row.update(ok=False, error=_first_error(e.detail))
            out.append(row)
        return Response({
            "preview": preview,
            "results": out,
            "applied": sum(1 for r in out if r.get("ok")) if not preview else 0,
        })

    def _rules_of(self, pc, rules, until):
        """What applying ``pc`` would do to the rules, for the preview; None
        when there was no time or it can't be told."""
        from compliance import whatif

        from .planned_changes import StaleValue, probe

        if time.monotonic() > until:
            return None
        try:
            with transaction.atomic():
                got = probe(pc, self.request, force=True, rules=rules)
        except (ValidationError, PermissionDenied, StaleValue, IntegrityError):
            return None  # applying it gives the reason
        return got and whatif.read(pc.tenant, self.request.user, *got)

    @action(detail=True, methods=["post"], url_path="cancel")
    def cancel(self, request, pk=None):
        """Decide not to do it. Writes nothing to the target."""
        pc = self.get_object()
        self._check_site(pc, "change")
        if pc.state != PlannedChangeState.PLANNED:
            raise ValidationError("This change is no longer open.")
        pc.state = PlannedChangeState.CANCELLED
        pc.save(update_fields=["state", "updated_at"])
        return Response(self.get_serializer(pc).data)

    @action(detail=False, methods=["get"], url_path="map")
    def map(self, request):
        """Every open plan grouped by target, for per-row badges.

        ONE request for a whole table - the indicator is affordable only because
        this never becomes an N+1. ``stale`` is deliberately absent: computing it
        means a live read per distinct model, which is the very thing this
        endpoint exists to avoid.
        """
        qs = self.get_queryset().filter(state=PlannedChangeState.PLANNED)
        qs = qs.select_related("task")
        targets: dict[str, dict] = {}
        for pc in qs:
            key = f"{pc.object_type}:{pc.object_id}"
            row = targets.setdefault(key, {
                "count": 0, "task_ids": set(), "task_id": None,
                "board_id": None, "task_title": "", "next_due": None,
                "samples": [],
            })
            row["count"] += 1
            if pc.task_id:
                row["task_ids"].add(str(pc.task_id))
            due = pc.effective_date
            if due is not None and (
                row["next_due"] is None or str(due) < row["next_due"]
            ):
                row["next_due"] = str(due)
            # Link to the earliest-dated task; fall back to the first seen.
            if pc.task_id and (row["task_id"] is None or (
                due is not None and str(due) == row["next_due"]
            )):
                row["task_id"] = str(pc.task_id)
                row["board_id"] = str(pc.task.board_id)
                row["task_title"] = pc.task.title
            for d in pc.display or []:
                if len(row["samples"]) >= 3:
                    break
                row["samples"].append({
                    "field": d.get("label") or d.get("field"),
                    "from": d.get("from", ""),
                    "to": d.get("to", ""),
                })
        for row in targets.values():
            row["tasks"] = len(row.pop("task_ids"))
        return Response({"targets": targets})


def _first_error(detail) -> str:
    """One readable line from a DRF error detail."""
    if isinstance(detail, dict):
        for key, val in detail.items():
            msg = _first_error(val)
            return msg if key in ("detail", "non_field_errors") else f"{key}: {msg}"
        return "Refused."
    if isinstance(detail, list):
        return _first_error(detail[0]) if detail else "Refused."
    return str(detail)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def assignable_users(request):
    """Who can be assigned a task in the active tenant.

    Deliberately NOT ``/api/users/``: that endpoint is gated on ``user.view``,
    so a NOC engineer with full task rights but no user-administration grant got
    a 403 and an empty assignee picker - assignment was effectively
    admin-only. Being able to *change tasks* is the right gate for "show me who
    to assign", and the payload is narrowed to match: id, username and display
    name for members of this tenant only.

    Email is included only for callers who may already read users, since it is
    personal data the task board has no need for.
    """
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    # Planning a change names a responsible person too.
    if not (
        rbac.has_action(request.user, tenant, "task", "change")
        or rbac.has_action(request.user, tenant, "task", "add")
        or rbac.has_action(request.user, tenant, "plannedchange", "add")
    ):
        raise PermissionDenied("task:change required.")

    from auth_api.people_api import tenant_members

    # Superusers and deployment admins operate across tenants; everyone else
    # sees the accounts that may work in this tenant - the same list as the
    # other people pickers.
    qs = tenant_members(tenant, request.user)
    search = (request.query_params.get("search") or "").strip()
    if search:
        qs = qs.filter(
            Q(username__icontains=search)
            | Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
        )
    with_email = rbac.has_action(request.user, tenant, "user", "view")
    rows = []
    for u in qs.select_related("profile").order_by("username")[:200]:
        full = f"{u.first_name} {u.last_name}".strip()
        rows.append({
            "id": u.id,
            "username": u.username,
            "display_name": full or u.username,
            "email": u.email if with_email else "",
            "avatar": people_now().avatar(u),
        })
    return Response({"results": rows})


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def assignable_groups(request):
    """Teams a task can be queued on - every access group with members.

    Same gate as ``assignable_users``: having task rights is what earns the
    picker, not user administration. The payload is name + member count only.
    """
    from django.contrib.auth.models import Group
    from django.db.models import Count

    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    if not (
        rbac.has_action(request.user, tenant, "task", "change")
        or rbac.has_action(request.user, tenant, "task", "add")
    ):
        raise PermissionDenied("task:change required.")

    rows = [
        {"id": g.id, "name": g.name, "member_count": g.n}
        for g in Group.objects.annotate(n=Count("user")).order_by("name")[:200]
    ]
    return Response({"results": rows})
