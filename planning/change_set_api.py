"""Change sets over the API: the list, one set with its changes, review and
merge (docs/features/change-sets.md). Adding a change is not here: it is the
ordinary write with the set named in a header (:mod:`planning.collecting`)."""
from __future__ import annotations

from django.db.models import Count
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from api.io_views import _run_response, truthy
from api.viewsets import TenantScopedViewSet

from . import change_set_access as access
from . import change_sets as engine
from .models import ChangeSet, ChangeSetState, PlannedChange, PlannedChangeKind


class ChangeSetSerializer(serializers.ModelSerializer):
    state_label = serializers.CharField(source="get_state_display", read_only=True)
    created_by_username = serializers.CharField(
        source="created_by.username", read_only=True, default=None)
    merged_by_username = serializers.CharField(
        source="merged_by.username", read_only=True, default=None)
    counts = serializers.SerializerMethodField()
    #: The last review still describes the set.
    reviewed = serializers.SerializerMethodField()

    class Meta:
        model = ChangeSet
        fields = [
            "id", "name", "description", "state", "state_label", "counts", "revision",
            "reviewed", "reviewed_at", "created_by", "created_by_username",
            "merged_at", "merged_by_username", "closed_at", "created_at", "updated_at",
        ]
        read_only_fields = [
            "state", "revision", "reviewed_at", "created_by", "merged_at", "closed_at",
            "created_at", "updated_at",
        ]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Give the change set a name.")
        return value

    def get_counts(self, obj) -> dict:
        n = {k: getattr(obj, f"{k}_n", None) for k in ("create", "update", "delete")}
        if n["create"] is None:
            n = {k: 0 for k in n}
            for kind in obj.changes().values_list("kind", flat=True):
                n[kind] += 1
        return n

    def get_reviewed(self, obj) -> bool:
        return obj.review is not None and obj.review_revision == obj.revision


def _with_counts(qs):
    """The three counts in one read: the planned changes hang off no reverse
    name, so they are counted from their side."""
    from django.db.models import OuterRef, Subquery
    from django.db.models.functions import Coalesce

    def n(kind):
        rows = (PlannedChange.in_sets.filter(change_set=OuterRef("pk"), kind=kind)
                .order_by().values("change_set").annotate(n=Count("pk")).values("n"))
        return Coalesce(Subquery(rows), 0)

    return qs.annotate(create_n=n("create"), update_n=n("update"), delete_n=n("delete"))


def change_row(pc, result=None) -> dict:
    """One change as the set's page lists it, with what the review said."""
    return {
        "id": str(pc.pk),
        "kind": pc.kind,
        "object_type": pc.object_type,
        "type_label": engine.label_of_type(pc.object_type),
        "object_id": str(pc.object_id) if pc.object_id else None,
        "name": (result or {}).get("name") or pc.title,
        "display": (result or {}).get("display") or pc.display,
        "added_by": pc.created_by.username if pc.created_by_id else None,
        "added_at": pc.created_at,
        "status": (result or {}).get("status"),
        "errors": (result or {}).get("errors", []),
        "conflicts": (result or {}).get("conflicts", []),
        "also": (result or {}).get("also") or (pc.made or {}).get("also", []),
    }


class ChangeSetViewSet(TenantScopedViewSet):
    """Changes prepared together, reviewed, and merged in one transaction."""

    queryset = ChangeSet.objects.select_related("created_by", "merged_by").order_by("-updated_at")
    serializer_class = ChangeSetSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]
    rbac_action_map = {
        "changes": "view", "types": "view", "marks": "view", "touched": "view",
        "review": "change",
        "merge": "change", "close": "change", "reopen": "change", "take_out": "change",
        "settle": "change",
    }
    extra_query_params = ("state",)

    def get_queryset(self):
        qs = super().get_queryset()
        tenant = self._tenant_or_403()
        from auth_api.drf import _action_for

        qs = access.fence(qs, self.request.user, tenant, _action_for(self, self.request))
        state = self.request.query_params.get("state")
        if self.action == "list" and state:
            wanted = [s for s in state.split(",") if s in ChangeSetState.values]
            qs = qs.filter(state__in=wanted)
        return _with_counts(qs)

    def _assert_write_in_site_scope(self, response, action):
        """A set has no site; ``fence`` decides, and a new one is the
        caller's own."""

    def perform_create(self, serializer):
        serializer.save(tenant=self._tenant_or_403(), created_by=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.state == ChangeSetState.MERGED:
            raise ValidationError("A merged change set is history and can't be edited.")
        serializer.save()

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="types")
    def types(self, request):
        """The object types a change set takes."""
        return Response({"types": sorted(engine.COLLECTABLE)})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="marks")
    def marks(self, request):
        """The live objects that open change sets edit or delete, keyed by
        type and id: one request for the mark on any page."""
        sets = access.fence(
            super().get_queryset(), request.user, self._tenant_or_403()
        ).filter(state=ChangeSetState.OPEN)
        return Response({"targets": access.marks(request, self._tenant_or_403(), sets)})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="changes")
    def changes(self, request, pk=None):
        """Every change of the set the caller may see, in order, with what the
        last review said about it while that review still holds."""
        cs = self.get_object()
        rows, hidden = access.visible_changes(request, cs.tenant, cs)
        review = cs.review if cs.review_revision == cs.revision else None
        found = {r["change"]: r for r in (review or {}).get("rows", [])}
        return Response({
            "changes": [change_row(pc, found.get(str(pc.pk))) for pc in rows],
            "hidden": hidden,
            "review": None if review is None else {
                "ok": review["ok"], "errors": review["errors"], "counts": review["counts"],
                "token": review["token"] if not hidden else None,
                "seconds": review.get("seconds"),
                "at": cs.reviewed_at,
                "by": cs.reviewed_by.username if cs.reviewed_by_id else None,
            },
        })

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="touched")
    def touched(self, request, pk=None):
        """The ids this set makes, each with its change: what the app needs to
        open a new object's form and to know its pages do not exist yet."""
        cs = self.get_object()
        rows, _hidden = access.visible_changes(request, cs.tenant, cs)
        return Response({
            "new": {i: str(pc.pk) for pc in rows for i in engine.made_ids(pc)},
            "edited": {str(pc.object_id): str(pc.pk) for pc in rows
                       if pc.kind != PlannedChangeKind.CREATE},
        })

    def _whole(self, request):
        cs = self.get_object()
        access.require_all(request, cs.tenant, cs)
        return cs

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="review")
    def review(self, request, pk=None):
        """Run every change and undo it all again: what a merge would do now,
        and everything that stands in its way. Writes nothing live."""
        cs = self._whole(request)
        try:
            engine.review(cs.tenant, request.user, cs, outer=request)
        except (engine.Busy, engine.TooLong) as exc:
            return _come_back(exc)
        return self.changes(request, pk=pk)

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="merge")
    def merge(self, request, pk=None):
        """Put every change live in one transaction, or none. ``{token}`` is
        the review's; without a current review the answer is 409. With
        ``background`` a large set merges as a background run: 202 and the
        ``run``."""
        cs = self._whole(request)
        token = str((request.data or {}).get("token") or "")
        if not token:
            raise ValidationError({"token": "Review the change set before merging it."})
        if truthy(request.data.get("background")):
            from . import merge_runs

            if merge_runs.is_large(cs):
                return _run_response(lambda: merge_runs.start(request, cs, token))
        try:
            report = engine.merge(cs.tenant, request.user, cs, token=token, outer=request)
        except (engine.NotReviewed, engine.Busy, engine.TooLong) as exc:
            detail, code = merge_problem(exc=exc)
            return Response({"detail": detail, "code": code}, status=409)
        if not report["merged"]:
            detail, code = merge_problem(report=report)
            return Response({"detail": detail, "code": code}, status=409)
        return Response(self.get_serializer(self.get_object()).data)

    def _set_state(self, request, frm, to):
        cs = self._whole(request)
        done = ChangeSet.objects.filter(pk=cs.pk, state=frm).exists()
        if not done:
            raise ValidationError(f"{cs.name} is {cs.get_state_display().lower()}.")
        cs = ChangeSet.objects.get(pk=cs.pk)
        cs.state = to
        cs.closed_at = timezone.now() if to == ChangeSetState.CLOSED else None
        cs.save(update_fields=["state", "closed_at", "updated_at"])
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], url_path="close")
    def close(self, request, pk=None):
        """Put the set away without merging it."""
        return self._set_state(request, ChangeSetState.OPEN, ChangeSetState.CLOSED)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], url_path="reopen")
    def reopen(self, request, pk=None):
        return self._set_state(request, ChangeSetState.CLOSED, ChangeSetState.OPEN)

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path=r"changes/(?P<change>[0-9a-f-]{36})/remove")
    def take_out(self, request, pk=None, change=None):
        """Take one change out of the set."""
        engine.take_out(self._whole(request), change)
        return self.changes(request, pk=pk)

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path=r"changes/(?P<change>[0-9a-f-]{36})/settle")
    def settle(self, request, pk=None, change=None):
        """``{field, keep}``: keep the set's value (``mine``) or the live one
        (``live``) for one field of an edit."""
        body = request.data if isinstance(request.data, dict) else {}
        engine.settle(self._whole(request), change, body.get("field"), body.get("keep"))
        return self.changes(request, pk=pk)


def _come_back(exc) -> Response:
    detail, code = merge_problem(exc=exc)
    return Response({"detail": detail, "code": code}, status=409)


def merge_problem(*, exc=None, report=None, seconds=engine.RUN_SECONDS) -> tuple[str, str]:
    """``(what to tell, code)`` for a merge that put nothing live."""
    if isinstance(exc, engine.NotReviewed):
        return "Something changed since the review. Review it again.", "not_reviewed"
    if isinstance(exc, engine.TooLong):
        return (f"This took more than {seconds} seconds, so it was undone. "
                "Split it into smaller change sets.", "too_long")
    if exc is not None:
        return ("Somebody else is saving one of these objects right now. Try again.", "busy")
    waiting = report["counts"]["waiting"]
    n = report["counts"]["problems"] - waiting
    return "Nothing was merged. " + (
        f"{n} change{'s' if n != 1 else ''} can't go live"
        + (f" and {waiting} depend on it." if waiting and n == 1
           else f" and {waiting} depend on them." if waiting else ".")
        if n else " ".join(report["errors"]) or "The change set is empty."), "merge_failed"


__all__ = ["ChangeSetViewSet", "change_row"]
