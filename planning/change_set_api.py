"""Change sets over the API: the list, one set with its changes, review and
merge (docs/features/change-sets.md). Adding a change is not here: it is the
ordinary write with the set named in a header (:mod:`planning.collecting`)."""
from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from api.io_views import _run_response, truthy
from api.views import _get_active_tenant
from api.viewsets import TenantScopedViewSet
from auth_api import rbac
from auth_api.people_api import named_members, tenant_groups
from auth_api.people_scope import PersonId, PersonName
from auth_api.people_scope import current as people_now
from compliance import whatif
from jobs.runs import QueueDown
from problems.sets import problems_of_set, solving

from . import (
    activity,
    approval,
    brief,
    change_set_types,
    change_set_writes,
    comparing,
    looking,
    merge_runs,
    proposing,
)
from . import change_set_access as access
from . import change_sets as engine
from . import undo as undoing
from .approval_api import ApprovalActions, approval_json, plainly, sites_of
from .approval_rules import missing
from .models import ChangeSet, ChangeSetEvent, ChangeSetState, PlannedChange, PlannedChangeKind
from .planned_changes import model_for_label


class ChangeSetSerializer(serializers.ModelSerializer):
    created_by = PersonId(source="created_by_id")
    created_by_username = PersonName(source="created_by")
    merged_by_username = PersonName(source="merged_by")
    submitted_by_username = PersonName(source="submitted_by")
    approved_by_username = PersonName(source="approved_by")
    counts = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    state_label = serializers.SerializerMethodField()
    #: Of an undo, or of merging again after one: the set it belongs to.
    origin = serializers.SerializerMethodField()
    undone_by_username = PersonName(source="undone_by")
    #: What a merged set's page offers, there only: ``redo`` when that is
    #: merging it again, until when, why not, and the round being prepared.
    undo = serializers.SerializerMethodField()
    #: How many times it was sent back, and whether it went live without the
    #: approval it needed.
    sent_back = serializers.SerializerMethodField()
    unapproved = serializers.SerializerMethodField()
    #: In a list asked for with ``?sites=1``: the names of the sites its
    #: changes are at, of those the reader may see.
    sites = serializers.SerializerMethodField()
    #: What proposed it, when that was not a person: ``{kind, name}``.
    proposer = serializers.SerializerMethodField()
    tell = serializers.SerializerMethodField()
    tell_user_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False, max_length=200)
    tell_group_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False, max_length=200)
    #: The last review still describes the set.
    reviewed = serializers.SerializerMethodField()

    class Meta:
        model = ChangeSet
        fields = [
            "origin", "redo", "undone_at", "undone_by_username", "undo",
            "id", "name", "description", "state", "state_label", "counts", "revision",
            "reviewed", "reviewed_at", "created_by", "created_by_username",
            "proposer", "sent_back", "unapproved", "sites",
            "submitted_at", "submitted_by_username", "approved_at", "approved_by_username",
            "merged_at", "merged_by_username", "merge_reason", "closed_at", "created_at",
            "updated_at",
            # What the people who approve go by, besides the changes.
            "risk", "planned_from", "planned_to", "impact", "rollback", "change_number",
            "change_url",
            # Whom it is told to besides the people at its sites.
            "tell", "tell_user_ids", "tell_group_ids",
        ]
        read_only_fields = [
            "state", "revision", "reviewed_at", "created_by", "submitted_at", "approved_at",
            "merged_at", "merge_reason", "closed_at",
            "created_at", "updated_at",
        ]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Give the change set a name.")
        return value

    def get_tell(self, obj) -> list[dict] | None:
        """On its own page; a picked person the reader may not see is left out."""
        if not self._alone():
            return None
        people = people_now()
        return [{"kind": "u", "id": u.pk, "name": people.name(u), "avatar": people.avatar(u)}
                for u in obj.tell_users.select_related("profile") if people.sees(u.pk)] + [
            {"kind": "g", "id": g.pk, "name": g.name, "avatar": None}
            for g in obj.tell_groups.order_by("name")]

    def _picked(self, qs, ids, what, had):
        """Those who are picked already may have left the tenant since."""
        found = {o.pk: o for o in qs.filter(pk__in=ids)}
        if self.instance is not None:
            found |= {o.pk: o for o in getattr(self.instance, had).filter(pk__in=ids)}
        if len(found) != len(set(ids)):
            raise serializers.ValidationError(f"Pick {what} of this tenant.")
        return list(found.values())

    def validate_tell_user_ids(self, ids):
        request = self.context["request"]
        return self._picked(named_members(_get_active_tenant(request), request.user), ids,
                            "people", "tell_users")

    def validate_tell_group_ids(self, ids):
        request = self.context["request"]
        return self._picked(tenant_groups(_get_active_tenant(request), request.user), ids,
                            "groups", "tell_groups")

    def _told(self, cs, users, groups):
        if users is not None:
            sees = people_now().sees
            # Somebody picked them whom this one doesn't see: they stay.
            cs.tell_users.set([*users, *(u for u in cs.tell_users.all() if not sees(u.pk))])
        if groups is not None:
            cs.tell_groups.set(groups)
        return cs

    def create(self, validated):
        tell = validated.pop("tell_user_ids", None), validated.pop("tell_group_ids", None)
        return self._told(super().create(validated), *tell)

    def update(self, cs, validated):
        tell = validated.pop("tell_user_ids", None), validated.pop("tell_group_ids", None)
        return self._told(super().update(cs, validated), *tell)

    def validate_change_url(self, value):
        if value and not value.lower().startswith(("http://", "https://")):
            raise serializers.ValidationError("A link starts with https:// or http://.")
        return value

    def validate(self, attrs):
        cs = self.instance
        start = attrs.get("planned_from", cs.planned_from if cs else None)
        end = attrs.get("planned_to", cs.planned_to if cs else None)
        if (start is None) != (end is None):
            raise serializers.ValidationError(
                {"planned_to" if start else "planned_from": "Give both, or neither."})
        if start and end <= start:
            raise serializers.ValidationError({"planned_to": "It ends before it starts."})
        return attrs

    def get_proposer(self, obj) -> dict | None:
        return {"kind": obj.proposer_kind, "name": obj.proposer_name} if (
            obj.proposer_kind) else None

    def _alone(self) -> bool:
        return getattr(self.context.get("view"), "action", None) != "list"

    def get_state(self, obj) -> str:
        return "undone" if obj.undone_at else obj.state

    def get_state_label(self, obj) -> str:
        if obj.origin_id and obj.state == ChangeSetState.MERGED:
            return "Done"
        return "Undone" if obj.undone_at else obj.get_state_display()

    def get_origin(self, obj) -> dict | None:
        return obj.origin and {"id": str(obj.origin_id), "name": obj.origin.name}

    def get_undo(self, obj) -> dict | None:
        if not self._alone() or obj.state != ChangeSetState.MERGED or obj.origin_id:
            return None
        blocked = undoing.why_not(obj)
        there = undoing.live_round(obj)
        return {"redo": obj.undone_at is not None, "blocked": blocked,
                "until": None if blocked else undoing.last_merge(obj).copy.until,
                "open": there and {"id": str(there.pk), "name": there.name,
                                   "state_label": there.get_state_display()}}

    def get_sent_back(self, obj) -> int:
        n = getattr(obj, "sent_back_n", None)
        return n if n is not None else obj.events.filter(
            kind=ChangeSetEvent.Kind.SENT_BACK).count()

    def get_unapproved(self, obj) -> bool:
        there = getattr(obj, "unapproved_n", None)
        return there if there is not None else obj.events.filter(
            kind=ChangeSetEvent.Kind.MERGED_UNAPPROVED).exists()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_sites(self, obj) -> list | None:
        return self.context["sites"].get(obj.pk, []) if "sites" in self.context else None

    def get_counts(self, obj) -> dict:
        n = {k: getattr(obj, f"{k}_n", None)
             for k in ("create", "update", "delete", "restore", "kept")}
        if n["create"] is None:
            n = {k: 0 for k in n}
            for kind, kept in obj.changes().values_list("kind", "made__kept"):
                n["kept" if kept else kind] += 1
        return n

    def get_reviewed(self, obj) -> bool:
        return obj.review is not None and obj.review_revision == obj.revision


def _with_counts(qs):
    """The counts in one read: the planned changes hang off no reverse
    name, so they are counted from their side."""
    from django.db.models import Exists, OuterRef, Subquery
    from django.db.models.functions import Coalesce

    every = PlannedChange.in_sets.filter(change_set=OuterRef("pk"))
    kept = every.filter(made__has_key="kept")  # by an undo

    def n(kind):
        rows = (kept if kind == "kept" else
                every.filter(kind=kind).exclude(made__has_key="kept"))
        rows = (rows.order_by().values("change_set").annotate(n=Count("pk")).values("n"))
        return Coalesce(Subquery(rows), 0)

    events = ChangeSetEvent.objects.filter(change_set=OuterRef("pk"))
    sent_back = (events.filter(kind=ChangeSetEvent.Kind.SENT_BACK).order_by()
                 .values("change_set").annotate(n=Count("pk")).values("n"))
    return qs.annotate(sent_back_n=Coalesce(Subquery(sent_back), 0),
                       unapproved_n=Exists(events.filter(
                           kind=ChangeSetEvent.Kind.MERGED_UNAPPROVED)),
                       create_n=n("create"), update_n=n("update"), delete_n=n("delete"),
                       restore_n=n("restore"), kept_n=n("kept"))


def change_row(pc, result=None) -> dict:
    """One change as the set's page lists it, with what the review said."""
    people, model = people_now(), model_for_label(pc.object_type)
    return {
        "id": str(pc.pk),
        "kind": pc.kind,
        "object_type": pc.object_type,
        "type_label": engine.label_of_type(pc.object_type),
        "object_id": str(engine.pk_in(model, pc.object_id)),
        "name": (result or {}).get("name") or pc.title,
        "display": people.displayed(
            model, (result or {}).get("display") or pc.display),
        "added_by": people.username(pc.created_by),
        "added_at": pc.created_at,
        # What an undo leaves: ``{"chosen", "also" or "for"}``.
        "kept": (pc.made or {}).get("kept"),
        "status": (result or {}).get("status"),
        "errors": (result or {}).get("errors", []),
        "conflicts": people.displayed(model, (result or {}).get("conflicts", [])),
        "notes": (result or {}).get("notes", []),
        # Of a deleted object that comes back: what does not.
        "lost": (pc.made or {}).get("lost", []),
        "also": (result or {}).get("also") or (pc.made or {}).get("also", []),
    }


def _steps(cs) -> list[dict]:
    """What happened to a set, latest first, with every time it was undone or
    merged again and the change set that did it."""
    people = people_now()
    steps = [{"id": str(e.pk), "kind": e.kind, "label": e.get_kind_display(),
              "by": people.stored(e.user_name, e.user_id), "by_id": people.id(e.user_id),
              "comment": people.scrub(e.comment) if e.kind == "withdrawn" and not e.data.get("own")
              else e.comment, "own": bool(e.data.get("own")),
              "at": e.created_at, "round": None}
             for e in cs.events.exclude(kind__in=activity.BESIDE)]
    again = [{**{k: v for k, v in r.items() if k != "user"},
              "by": people.username(r["user"]) or "",
              "by_id": people.id(r["user"].pk if r["user"] else None)} for r in rounds(cs)]
    return sorted(steps + again, key=lambda s: s["at"], reverse=True) if again else steps


def rounds(cs) -> list[dict]:
    """The times a merged set was undone or merged again."""
    if cs.state != ChangeSetState.MERGED or cs.origin_id:
        return []
    return [{"id": str(r.pk), "kind": "merged_again" if r.redo else "undone",
             "label": "Merged again" if r.redo else "Undone", "user": r.merged_by,
             "comment": r.merge_reason, "at": r.merged_at,
             "round": {"id": str(r.pk), "name": r.name}}
            for r in undoing.rounds_of(cs)]


class ChangeSetViewSet(ApprovalActions, TenantScopedViewSet):
    """Changes prepared together, reviewed, and merged in one transaction."""

    queryset = ChangeSet.objects.select_related(
        "created_by", "merged_by", "submitted_by", "approved_by", "undone_by",
        "origin").order_by("-updated_at")
    serializer_class = ChangeSetSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]
    rbac_action_map = {
        "changes": "view", "types": "view", "people": "change", "marks": "view", "touched": "view",
        "review": "change", "submit": "change", "approve": "approve",
        # Either approver sends back: approval.may_send_back.
        "send_back": "view", "approve_business": "approve_business", "waiting": "view",
        "report": "view",
        # Taking back one's own word, and talking, take no more than seeing it.
        "withdraw_approval": "view", "activity": "view", "comment": "view",
        "edit_comment": "view", "delete_comment": "view", "mentions": "view",
        "merge": "merge", "close": "change", "reopen": "change", "take_out": "change",
        "settle": "change", "undo": "add",
    }
    extra_query_params = ("state", "waiting", "without_approval", "author", "approver",
                          "submitted_by", "sites")

    def get_queryset(self):
        qs = super().get_queryset()
        tenant = self._tenant_or_403()
        from auth_api.drf import _action_for

        qs = access.fence(qs, self.request.user, tenant, _action_for(self, self.request))
        if self.action == "list":
            qs = access.of_people(qs, self.request)
        state = self.request.query_params.get("state")
        narrowed = self._narrow(self.request, qs) if self.action == "list" else None
        if narrowed is not None:
            qs = narrowed
        elif self.action == "list":
            # An undo is found here while somebody has to do something with it;
            # after that it is part of its set's page.
            qs = access.listed(qs)
            if state:
                wanted = set(state.split(","))
                undone = access.UNDONE
                match = Q(state__in=wanted & set(ChangeSetState.values)) & ~undone
                qs = qs.filter(match | undone if "undone" in wanted else match)
        return _with_counts(qs)

    def get_serializer(self, *args, **kwargs):
        ser = super().get_serializer(*args, **kwargs)
        if self.action == "list" and args and self.request.query_params.get("sites") == "1":
            ser.context["sites"] = access.sites_of_sets(
                self.request, self._tenant_or_403(), list(args[0]))
        return ser

    def _assert_write_in_site_scope(self, response, action):
        """A set has no site; ``fence`` decides, and a new one is the
        caller's own."""

    def perform_create(self, serializer):
        serializer.save(tenant=self._tenant_or_403(), created_by=self.request.user,
                        **proposing.stamp_of(self.request))

    def perform_update(self, serializer):
        if serializer.instance.state == ChangeSetState.MERGED:
            raise ValidationError("A merged change set is history and can't be edited.")
        before = activity.before(serializer.instance)
        had = missing(serializer.instance)
        with transaction.atomic():
            cs = serializer.save()
            activity.changed(cs, self.request.user, before)
            approval.edited(cs, self.request.user, before)
            approval.check_fields(cs, had)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="people")
    def people(self, request):
        """Whom an author can have told: the people and groups of the tenant."""
        tenant = self._tenant_or_403()
        shown = people_now()
        return Response({
            "people": [{"id": u.pk, "name": shown.name(u), "avatar": shown.avatar(u)}
                       for u in named_members(tenant, request.user).select_related("profile")
                       .order_by("first_name", "last_name", "username")[:1000]],
            "groups": list(tenant_groups(tenant, request.user).order_by("name")
                           .values("id", "name"))})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="types")
    def types(self, request):
        """The object types a change set takes, and per type (or viewset
        without one) that it doesn't, the reason. ``writes``: the rules for a
        request (:mod:`planning.change_set_writes`)."""
        return Response({"types": sorted(engine.COLLECTABLE), "writes": change_set_writes.rules(),
                         "refused": {**change_set_types.LATER, **change_set_types.NEVER}})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="marks")
    def marks(self, request):
        """The live objects that open change sets edit or delete, keyed by
        type and id: one request for the mark on any page."""
        return Response({"targets": access.marks(
            request, self._tenant_or_403(), self._others(request))})

    def _others(self, request):
        """The open sets the caller may see."""
        return access.fence(
            super().get_queryset(), request.user, self._tenant_or_403()
        ).filter(state__in=ChangeSetState.live())

    @extend_schema(parameters=[OpenApiParameter("with", OpenApiTypes.UUID, required=True)],
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="compare")
    def compare(self, request, pk=None):
        """The objects this set and the one in ``?with=`` both change or
        delete, and the fields both change."""
        cs = self.get_object()
        try:
            other = access.fence(
                super().get_queryset(), request.user, cs.tenant
            ).get(pk=request.query_params.get("with"))
        except (ChangeSet.DoesNotExist, DjangoValidationError, ValueError):
            raise ValidationError({"with": ["Name another change set."]}) from None
        return Response({
            "with": {"id": str(other.pk), "name": other.name},
            **comparing.compare(request, cs.tenant, cs, other)})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="changes")
    def changes(self, request, pk=None):
        """Every change of the set the caller may see, in order, with what the
        last review said about it while that review still holds."""
        cs = self.get_object()
        rows, hidden = access.visible_changes(request, cs.tenant, cs)
        review = cs.review if cs.review_revision == cs.revision else None
        checks = (review or {}).get("checks")
        found = {r["change"]: r for r in (review or {}).get("rows", [])}
        where = sites_of(request, cs, rows)
        facts = brief.facts(rows)
        return Response({
            "changes": [{**(row := change_row(pc, found.get(str(pc.pk)))),
                         "facts": facts(pc, row["display"]), "between": facts.between(pc),
                         "type_many": engine.many_of_type(pc.object_type),
                         "site": where["by_id"].get(str(pc.object_site_id), "")}
                        for pc in rows],
            "hidden": hidden,
            "review": None if review is None else {
                "ok": review["ok"], "errors": review["errors"], "counts": review["counts"],
                "token": review["token"] if not hidden else None,
                "seconds": review.get("seconds"),
                # A choice was made since: nothing goes live before the next.
                "stale": bool(review.get("stale")),
                "at": cs.reviewed_at,
                "by": people_now().username(cs.reviewed_by),
                # The compliance rules it would newly fail or meet; null when
                # there are none, or they could not be checked.
                "rules": checks and {
                    **whatif.read(cs.tenant, request.user, checks,
                                  {i for pc in rows for i in engine.made_ids(pc)}
                                  if cs.state != ChangeSetState.MERGED else frozenset()),
                    "may_override": whatif.may_override(request.user, cs.tenant)},
            },
            # Reviewed, and changed since: that review says nothing any more.
            "outdated": {"at": cs.reviewed_at, "by": people_now().username(cs.reviewed_by)}
            if review is None and cs.review and cs.state in ChangeSetState.live() else None,
            "approval": approval_json(request, cs, hidden),
            # What it does and where, for whoever doesn't read the changes.
            "plainly": plainly(cs, rows, where),
            "sites": {"names": where["names"], "shared": where["shared"]},
            # The problems it is to fix, and how many the reader can't open.
            "problems": problems_of_set(request, cs),
            # Of an undo or its way back: what merging it does, in sentences.
            "in_words": undoing.in_words(cs, [
                pc for pc in rows
                if found.get(str(pc.pk), {}).get("notes") != ["Already gone"]])
            if cs.origin_id else [],
            "events": _steps(cs),
            # Other open sets that change the same objects.
            "others": comparing.others(request, cs.tenant, cs, rows, self._others(request))
            if cs.state in ChangeSetState.live() else [],
            # The review or approval in the background that the reader started.
            "run": (run := merge_runs.reviewing(cs, request.user)
                    if cs.state in ChangeSetState.live() else None) and {
                "id": str(run.pk), "approves": bool(run.params["token"]),
                "done": run.done, "total": run.total, "state": run.state},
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
            "edited": {change_row(pc)["object_id"]: str(pc.pk) for pc in rows
                       if pc.kind not in PlannedChangeKind.born()},
            "deleted": [change_row(pc)["object_id"] for pc in rows
                        if pc.kind == PlannedChangeKind.DELETE],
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
        out = self._run_or(
            request, cs, lambda: merge_runs.start_review(request, cs),
            lambda how: engine.review(cs.tenant, request.user, cs, outer=request, **how))
        return out if isinstance(out, Response) else self.changes(request, pk=pk)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], url_path="undo")
    def undo(self, request, pk=None):
        """Prepare the undo of a merged set, or merging it again once it is
        undone, and review it: a change set of its own, which is merged like
        any other. Answers that set; the one already being prepared when there
        is one. Nothing is put back yet."""
        cs = self._whole(request)
        if not cs.origin_id:
            access.require_all(request, cs.tenant, undoing.last_merge(cs))
        if not rbac.has_action(request.user, cs.tenant, access.SLUG, "change"):
            raise PermissionDenied("You need the right to change change sets.")
        undo = undoing.prepare(cs.tenant, request.user, cs)
        if undo.state != ChangeSetState.OPEN:
            pass  # under an approver's hands
        elif merge_runs.is_large(undo):
            if undo.review_revision != undo.revision and not merge_runs.reviewing(
                    undo, request.user):
                try:
                    merge_runs.start_review(request, undo)
                except QueueDown:
                    pass  # its page offers Review
        else:
            try:
                engine.review(cs.tenant, request.user, undo, outer=request)
            except (engine.Busy, engine.TooLong):
                pass  # its page offers Review
        undo = self.queryset.get(pk=undo.pk)
        return Response(self.get_serializer(undo).data, status=201)

    @staticmethod
    def _run_or(request, cs, start, now):
        """``now(how)``, or the answer of a background run when the caller takes
        one (``background``) and the set is large - or turns out to be too much
        for a request. Without a queue it is tried here all the same."""
        takes_run = isinstance(request.data, dict) and truthy(request.data.get("background"))
        if takes_run and merge_runs.is_large(cs):
            out = _run_response(start)
            if out.status_code != 503:
                return out
            takes_run = False
        try:
            return now({"seconds": merge_runs.TRY_SECONDS} if takes_run else {})
        except (engine.Busy, engine.TooLong) as exc:
            if takes_run and (out := _run_response(start)).status_code != 503:
                return out
            return _come_back(exc)

    def _answer(self):
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], url_path="submit")
    def submit(self, request, pk=None):
        """Ask for the second person. Needs a review without problems."""
        cs = self._whole(request)
        approval.submit(cs.tenant, request.user, cs)
        return self._answer()

    @extend_schema(request=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="approve")
    def approve(self, request, pk=None):
        """Be the second person. ``{token}`` is the review's. The set runs as
        the caller first, so every right it needs is theirs. A person does this,
        signed in: never an API token."""
        proposing.by_a_person(request)
        cs, token = self._whole(request), self._token(request)
        comment = request.data.get("comment")
        try:
            out = self._run_or(
                request, cs, lambda: merge_runs.start_review(request, cs, token, comment),
                lambda how: approval.approve(cs.tenant, request.user, cs, token=token,
                                             outer=request, comment=comment, **how))
        except engine.NotReviewed:
            return _review_again()
        return out if isinstance(out, Response) else self._answer()

    @extend_schema(request=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="send-back")
    def send_back(self, request, pk=None):
        """``{comment}``: say what has to change. The set is open again."""
        proposing.by_a_person(request)
        cs = self._whole(request)
        body = request.data if isinstance(request.data, dict) else {}
        approval.send_back(cs.tenant, request.user, cs, body.get("comment"))
        return self._answer()

    @staticmethod
    def _token(request) -> str:
        body = request.data if isinstance(request.data, dict) else {}
        token = str(body.get("token") or "")
        if not token:
            raise ValidationError({"token": "Review the change set first."})
        return token

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="merge")
    def merge(self, request, pk=None):
        """Put every change live in one transaction, or none. ``{token}`` is
        the review's; without a current review the answer is 409, and so it is
        when a second person must approve and nobody has. ``{reason}`` merges
        without one, for whoever holds ``merge_unapproved``.

        A compliance rule set to block that would newly fail answers 409 with
        ``code`` ``rule_blocked``; ``{past_rule}``, a reason, goes past it for
        whoever holds ``override_block`` on compliance rules. An approved set
        outside its planned time answers ``outside_window``;
        ``{outside_window}``, a reason, merges it now all the same.

        ``{solve: {problem, text, at_fault}}`` solves a linked problem with it:
        both happen, or neither.

        With ``background`` a large set merges as a background run: 202 and
        the ``run``."""
        cs = self._whole(request)
        token = self._token(request)
        why = {"unapproved": request.data.get("reason"),
               "past_rule": request.data.get("past_rule"),
               "outside": request.data.get("outside_window")}
        solve = request.data.get("solve") or None
        then = solving(request, cs, solve)
        try:
            report = self._run_or(
                request, cs, lambda: merge_runs.start(request, cs, token, why, solve),
                lambda how: engine.merge(cs.tenant, request.user, cs, token=token,
                                         outer=request, then=then, **why, **how))
            if isinstance(report, Response):
                return report
        except NOT_MERGED as exc:
            detail, code = merge_problem(cs.tenant, request.user, exc=exc)
            return Response({"detail": detail, "code": code}, status=409)
        if not report["merged"]:
            detail, code = merge_problem(cs.tenant, request.user, report=report)
            return Response({"detail": detail, "code": code}, status=409)
        return self._answer()

    @transaction.atomic
    def _set_state(self, request, frm, to):
        cs = self._whole(request)
        cs = ChangeSet.objects.select_for_update().get(pk=cs.pk)
        if cs.state not in frm:
            raise ValidationError(f"{cs.name} is {cs.get_state_display().lower()}.")
        if to == ChangeSetState.OPEN and cs.origin_id:
            undoing.check_reopen(cs)
        approval.clear(cs)
        cs.state = to
        closed = to == ChangeSetState.CLOSED
        if closed:
            looking.forget(cs)
        cs.closed_at = timezone.now() if closed else None
        cs.save(update_fields=[*approval.CLEARED, "closed_at"])
        kinds = ChangeSetEvent.Kind
        approval.note(cs, kinds.CLOSED if closed else kinds.REOPENED, request.user)
        return self._answer()

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], url_path="close")
    def close(self, request, pk=None):
        """Put the set away without merging it."""
        return self._set_state(request, ChangeSetState.live(), ChangeSetState.CLOSED)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], url_path="reopen")
    def reopen(self, request, pk=None):
        return self._set_state(request, [ChangeSetState.CLOSED], ChangeSetState.OPEN)

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path=r"changes/(?P<change>[0-9a-f-]{36})/remove")
    def take_out(self, request, pk=None, change=None):
        """Take one change out of the set."""
        engine.take_out(self._whole(request), change, request.user)
        return self.changes(request, pk=pk)

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path=r"changes/(?P<change>[0-9a-f-]{36})/settle")
    def settle(self, request, pk=None, change=None):
        """``{field, keep}``: keep the set's value (``mine``) or the live one
        (``live``) for one field of an edit."""
        body = request.data if isinstance(request.data, dict) else {}
        engine.settle(self._whole(request), change, body.get("field"), body.get("keep"),
                      request.user)
        return self.changes(request, pk=pk)


def _review_again() -> Response:
    return _come_back(engine.NotReviewed())


def _come_back(exc) -> Response:
    detail, code = merge_problem(None, None, exc=exc)
    return Response({"detail": detail, "code": code}, status=409)


#: What keeps a set from going live without being anybody's mistake.
NOT_MERGED = (whatif.Blocked, engine.NotReviewed, engine.NotApproved,
              engine.ApprovalOutdated, engine.OutsideWindow, engine.Busy, engine.TooLong)

_WHY_NOT = {
    engine.NotReviewed: ("Something changed since the review. Review it again.", "not_reviewed"),
    engine.NotApproved: ("A second person must approve this change set first.", "not_approved"),
    engine.ApprovalOutdated: (
        "Live data changed, so this comes out differently from what was approved. "
        "Nothing was merged. Review and submit it again.", "approval_outdated"),
    engine.OutsideWindow: (
        "It is approved for another time. Give a reason to merge it now.", "outside_window"),
    engine.Busy: ("Somebody else is saving one of these objects right now. Try again.", "busy"),
}


def merge_problem(tenant, user, *, exc=None, report=None,
                  seconds=None) -> tuple[str, str]:
    """``(what to tell, code)`` for a merge that put nothing live: one of
    :data:`NOT_MERGED`, or the report of a set that has problems."""
    if isinstance(exc, whatif.Blocked):
        return ("Nothing was merged. " + whatif.summary(tenant, user, exc.found, exc.new),
                "rule_blocked")
    if isinstance(exc, engine.TooLong):
        long = seconds or engine.RUN_SECONDS
        return (f"This took more than {f'{long // 60} minutes' if long >= 120 else f'{long} seconds'}"
                ", so it was undone. " + (
                    "Split it into smaller change sets." if long > engine.RUN_SECONDS
                    else "Send background: true to run it in the background."), "too_long")
    if exc is not None:
        return _WHY_NOT[type(exc)]
    waiting = report["counts"]["waiting"]
    n = report["counts"]["problems"] - waiting
    return "Nothing was merged. " + (
        f"{n} change{'s' if n != 1 else ''} can't go live"
        + (f" and {waiting} depend on it." if waiting and n == 1
           else f" and {waiting} depend on them." if waiting else ".")
        if n else " ".join(report["errors"]) or "The change set is empty."), "merge_failed"


__all__ = ["ChangeSetViewSet", "change_row"]
