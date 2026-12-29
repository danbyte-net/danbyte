"""The approval side of change sets over the API: the tenant's rules, what a
set's page shows about its approvals, the business approval, the list of what
waits for a person, and the report of who decided what
(docs/features/change-sets.md)."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import timedelta
from html import escape

from django.contrib.auth.models import Group
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.views import _get_active_tenant
from auth_api import rbac
from auth_api.people_scope import current as people_now
from auth_api.permissions import can_manage_admin

from . import activity, approval, approval_rules, approval_ways, proposing
from . import change_set_access as access
from . import change_sets as engine
from .approval_rules import BUSINESS, TECHNICAL, When
from .models import (
    ApprovalKind,
    ApprovalRule,
    ChangeSet,
    ChangeSetEvent,
    ChangeSetRisk,
    ChangeSetState,
    PlannedChangeKind,
)
from .planned_changes import model_for_label

#: How far back the list of merges without approval goes.
WITHOUT_DAYS = 90

#: The group **Create the group** makes, for those who decide without editing.
DECIDERS = "Service delivery managers"


# ─── The rules ───────────────────────────────────────────────────────────────

class ApprovalRuleSerializer(serializers.ModelSerializer):
    condition = serializers.SerializerMethodField()
    technical_group_name = serializers.SerializerMethodField()
    business_group_name = serializers.SerializerMethodField()
    #: What it is about that is gone, so that it counts for every set.
    problem = serializers.SerializerMethodField()
    #: Why nobody can meet it, and what the reader can do (approval_ways).
    stuck = serializers.SerializerMethodField()
    match = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, max_length=200)

    class Meta:
        model = ApprovalRule
        fields = ["id", "when", "match", "technical", "business", "technical_group",
                  "business_group", "condition", "technical_group_name",
                  "business_group_name", "problem", "stuck", "created_at", "updated_at"]
        extra_kwargs = {k: {"max_value": approval_rules.MAX_PEOPLE}
                        for k in ("technical", "business")}

    def get_condition(self, obj) -> str:
        return approval_rules.condition(obj)

    def get_technical_group_name(self, obj) -> str:
        return approval_rules.group_name(obj, "technical")

    def get_business_group_name(self, obj) -> str:
        return approval_rules.group_name(obj, "business")

    def get_problem(self, obj) -> str:
        gone = approval_rules._gone(obj)
        return (f"{', '.join(gone)} no longer exists, so this counts for every change set."
                if gone else "")

    def get_stuck(self, obj) -> list[dict]:
        return approval_ways.of_rule(obj, self.context["request"].user)

    def validate(self, attrs):
        old = self.instance

        def get(key, default):
            return attrs.get(key, getattr(old, key) if old else default)

        rule = ApprovalRule(
            tenant=self.context["tenant"], when=get("when", When.ALWAYS),
            match=list(dict.fromkeys(get("match", []))),
            technical=get("technical", 0), business=get("business", 0),
            technical_group=get("technical_group", None),
            business_group=get("business_group", None))
        errors = {}
        if not rule.technical and not rule.business:
            errors["technical"] = ["Ask for at least one approval."]
        for kind in ("technical", "business"):
            pk = getattr(rule, f"{kind}_group")
            if not getattr(rule, kind):
                setattr(rule, f"{kind}_group", None)
            elif pk is not None and not Group.objects.filter(pk=pk).exists() or (
                    pk is not None and pk != getattr(old, f"{kind}_group", None)
                    and not _groups(self.context["request"].user, rule.tenant
                                    ).filter(pk=pk).exists()):
                errors[f"{kind}_group"] = ["Pick a group that exists."]
        if rule.when in (When.ALWAYS, When.DELETES):
            rule.match = []
        elif not rule.match:
            errors["match"] = ["Pick at least one."]
        elif rule.when == When.TYPES and set(rule.match) - set(engine.COLLECTABLE):
            errors["match"] = ["A change set doesn't take that type."]
        elif rule.when == When.RISK and len(rule.match) != 1:
            errors["match"] = ["Pick one risk."]
        elif approval_rules._gone(rule):
            errors["match"] = ["Pick what exists."]
        if errors:
            raise serializers.ValidationError(errors)
        rule.names = approval_rules.named(rule)
        for kind in ("technical", "business"):
            pk = getattr(rule, f"{kind}_group")
            if pk is not None:
                rule.names[f"group:{pk}"] = approval_rules.group_name(rule, kind)
        return {f: getattr(rule, f) for f in (
            "when", "match", "names", "technical", "business", "technical_group",
            "business_group")}


class _TenantAdmin(IsAuthenticated):
    """The people who may change the tenant's settings. The rules are no RBAC
    type: "all object types" with add and change would hand them to whoever
    they are there to check."""

    def has_permission(self, request, view):
        tenant = _get_active_tenant(request)
        return (super().has_permission(request, view) and tenant is not None
                and can_manage_admin(request.user, tenant))


def _groups(user, tenant):
    """The groups a rule can name: everybody's for who works across tenants,
    else those of this tenant and those its rules name already. Another
    tenant's are not theirs to know of."""
    from auth_api.people_api import tenant_groups

    named = {pk for pair in ApprovalRule.objects.filter(tenant=tenant).values_list(
        "technical_group", "business_group") for pk in pair} - {None}
    return Group.objects.filter(
        Q(pk__in=tenant_groups(tenant, user).values("pk")) | Q(pk__in=named)).order_by("name")


class ApprovalRuleViewSet(viewsets.ModelViewSet):
    """When change sets need approval, and by whom."""

    queryset = ApprovalRule.objects.all()
    serializer_class = ApprovalRuleSerializer
    permission_classes = [_TenantAdmin]
    pagination_class = None
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return self.queryset.filter(tenant=_get_active_tenant(self.request))

    def get_serializer_context(self):
        return {**super().get_serializer_context(),
                "tenant": _get_active_tenant(self.request)}

    def list(self, request, *args, **kwargs):
        tenant = _get_active_tenant(request)
        if approval.required(tenant) and not self.get_queryset().exists():
            approval_rules.set_simple(tenant, True)  # the switch, set another way
        return super().list(request, *args, **kwargs)

    def _changed(self):
        tenant = _get_active_tenant(self.request)
        approval_rules.follow(tenant)
        approval.rules_changed(tenant, self.request.user)

    @transaction.atomic
    def perform_create(self, serializer):
        serializer.save(tenant=_get_active_tenant(self.request))
        self._changed()

    @transaction.atomic
    def perform_update(self, serializer):
        serializer.save()
        self._changed()

    @transaction.atomic
    def perform_destroy(self, instance):
        instance.delete()
        self._changed()

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="options")
    def options_(self, request):
        """What the form offers: the types, the groups with how many of their
        members can give each approval and whether they have any right in this
        tenant (``here``), and whether the caller may make the group for those
        who decide. ``only_you``: the approvals nobody but the caller can give."""
        from auth_api.site_access import may_set_up

        tenant = _get_active_tenant(request)
        can = {kind: approval.able(tenant, kind) for kind in (TECHNICAL, BUSINESS)}
        members = defaultdict(set)
        for group, user in Group.objects.values_list("pk", "user"):
            members[group].add(user)
        here = approval_ways.grants_here(tenant)
        groups = list(_groups(request.user, tenant).select_related("site_access__tenant"))

        def counts(ids_of):
            able = {str(k): ids_of(ids) for k, ids in can.items()}
            return {**{k: len(ids) for k, ids in able.items()},
                    "only_you": [k for k, ids in able.items() if ids == {request.user.pk}]}

        return Response({
            "types": [{"value": k, "label": v} for k, v in sorted(
                approval_rules.labels().items(), key=lambda kv: kv[1].lower())],
            "groups": [{"id": g.pk, "name": g.name, "here": g.pk in here,
                        "made_for": approval_ways.made_for(g, tenant, request.user),
                        **counts(lambda ids, g=g: members[g.pk] & ids)} for g in groups],
            "anybody": counts(lambda ids: ids),
            "group_to_make": DECIDERS if may_set_up(request.user, tenant)
            and not Group.objects.filter(name=DECIDERS).exists() else None,
        })

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="group")
    @transaction.atomic
    def group(self, request):
        """Make the group for those who decide without editing: it sees
        everything in this tenant and gives the business approval. Nobody is
        in it yet. A group of that name is left as it is."""
        from auth_api.models import GroupProfile, ObjectPermission
        from auth_api.site_access import may_set_up

        proposing.by_a_person(request)
        tenant = _get_active_tenant(request)
        if not may_set_up(request.user, tenant):
            raise PermissionDenied("Only an administrator of the installation makes groups.")
        if Group.objects.filter(name=DECIDERS).exists():
            raise ValidationError(f"There is a group {DECIDERS} already.")
        group = Group.objects.create(name=DECIDERS)
        GroupProfile.objects.update_or_create(group=group, defaults={
            "description": "See everything and give the business approval on change sets. "
                           "No right to edit."})
        perm = ObjectPermission.objects.create(
            name=f"{DECIDERS} - {tenant.name}"[:ObjectPermission._meta.get_field(
                "name").max_length],
            description="View everything, and approve change sets for the business.",
            enabled=True, object_types=["*"], actions=["view", "approve_business"])
        perm.tenants.add(tenant)
        perm.groups.add(group)
        return Response({"id": group.pk, "name": group.name}, status=201)

    def _named(self, data):
        """The group and the kind of approval a request names."""
        kind = data.get("kind")
        if kind not in ApprovalKind.values:
            raise ValidationError({"kind": "technical or business."})
        raw = str(data.get("group") or "")
        group = (_groups(self.request.user, _get_active_tenant(self.request))
                 .filter(pk=raw).first() if raw.isdecimal() else None)
        if raw and group is None:
            raise ValidationError({"group": "Pick a group that exists."})
        return group, ApprovalKind(kind)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="why")
    def why(self, request):
        """``?kind=&people=&group=``: what would keep an approval from being
        given, and what the caller can do about it; ``null`` when nothing."""
        params = request.query_params
        group, kind = self._named(params)
        people = params.get("people") or "1"
        return Response({"stuck": approval_ways.why(
            _get_active_tenant(request), kind, int(people) if people.isdecimal() else 1,
            group.pk if group else None, request.user)})

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get", "post"], url_path="allow")
    @transaction.atomic
    def allow(self, request):
        """GET ``?group=&kind=``: ``says``, the right the group would get, in
        words. POST ``{group, kind, says}`` gives it. Takes what the
        Permissions page takes, and a person who is signed in."""
        tenant = _get_active_tenant(request)
        reading = request.method == "GET"
        group, kind = self._named(request.query_params if reading else request.data)
        if group is None:
            raise ValidationError({"group": "Pick a group that exists."})
        if reading:
            found = approval_ways.proposal(tenant, kind, group)
            return Response({"says": found and found["says"]})
        proposing.by_a_person(request)
        approval_ways.allow(request, tenant, kind, group, request.data.get("says"))
        return Response({"ok": True}, status=201)

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get", "post"], url_path="people")
    @transaction.atomic
    def people(self, request):
        """GET ``?group=``: who can be added to it. POST ``{group, users}``
        adds them. Takes what the Users page takes, and a person who is signed
        in."""
        from auth_api.permissions import can_manage_deployment

        proposing.by_a_person(request)
        if not can_manage_deployment(request.user):
            raise PermissionDenied("Only an administrator of the installation changes groups.")
        tenant = _get_active_tenant(request)
        data = request.query_params if request.method == "GET" else request.data
        group, _kind = self._named({"group": data.get("group"), "kind": "technical"})
        if group is None:
            raise ValidationError({"group": "Pick a group that exists."})
        if request.method == "GET":
            shown = people_now()
            return Response({
                # Where else its rights reach: whoever is added gets those too.
                "elsewhere": approval_ways.elsewhere(group, tenant), "people": [
                {"id": u.pk, "name": shown.name(u), "avatar": shown.avatar(u)}
                for u in approval_ways.candidates(request, tenant, group)
                .select_related("profile")[:1000]]})
        ids = data.get("users")
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise ValidationError({"users": "A list of ids."})
        return Response({"added": approval_ways.add_people(request, tenant, group, ids)})


# ─── What a set's page shows ─────────────────────────────────────────────────

_VERBS = ((PlannedChangeKind.CREATE, "Adds"), (PlannedChangeKind.RESTORE, "Brings back"),
          (PlannedChangeKind.UPDATE, "Changes"), (PlannedChangeKind.DELETE, "Deletes"))


def _roles(rows) -> str:
    """What new devices are, by the names of their roles: " (Access switch)"."""
    from api.models import DeviceRole

    ids = {(pc.payload or {}).get("role_id") for pc in rows
           if pc.object_type == "api.device"} - {None}
    names = list(DeviceRole.objects.filter(
        tenant_id=rows[0].tenant_id, pk__in=ids).order_by("name").values_list("name", flat=True))
    return f" ({', '.join(names)})" if 0 < len(names) <= 3 else ""


def plainly(cs, rows, where: dict) -> list[str]:
    """What the set does, for somebody who doesn't read the changes:
    ``["Adds 1 site, 6 devices (Access switch) and 40 cables at Utrecht."]``.
    ``where``: :func:`sites_of`."""
    out = []
    at = f" at {where['names'][0]}" if len(where["names"]) == 1 and not where["shared"] else ""
    for kind, verb in _VERBS:
        mine = [pc for pc in rows if pc.kind == kind and not (pc.made or {}).get("kept")
                and model_for_label(pc.object_type) is not None]
        if not mine:
            continue
        if len(mine) == 1:
            label = engine._in_text(engine.label_of_type(mine[0].object_type))
            said = f"the {label} {mine[0].title}"
        else:
            n: dict = defaultdict(int)
            for pc in mine:
                n[model_for_label(pc.object_type)] += 1
            parts = []
            for model, count in sorted(n.items(), key=lambda kv: kv[1]):
                part = engine._counted({model: count})[0]
                roles = (_roles(mine) if kind == PlannedChangeKind.CREATE
                         and model._meta.model_name == "device" else "")
                parts.append(f"{part['count']} {part['label']}{roles}")
            said = " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)
        out.append(f"{verb} {said}{at}.")
    return out


def sites_of(request, cs, rows) -> dict:
    """The sites a set changes something at, new ones included: the names the
    reader may see, and whether it also changes what is at no site."""
    from api.models import Site

    ids = {str(pc.object_site_id) for pc in rows if pc.object_site_id}
    ids |= {str(pc.far_site_id) for pc in rows if pc.far_site_id}
    facts = approval.facts_of(cs) or {}
    ids |= set(facts.get("sites") or [])
    seen = rbac.restrict_queryset(
        Site.objects.filter(tenant=cs.tenant, pk__in=ids), request.user, cs.tenant,
        "site", "view")
    names = {str(pk): name for pk, name in seen.values_list("pk", "name")}
    for pc in rows:
        if pc.object_type == "api.site":
            names[str(pc.object_id)] = pc.title
    return {"names": sorted(names.values(), key=str.lower), "by_id": names,
            "shared": bool(facts.get("anywhere"))}


def _asked(cs) -> tuple[approval.Standing, bool]:
    """What it needs now, or, once it is merged, what it needed then."""
    if cs.state != ChangeSetState.MERGED:
        return approval.standing(cs), True
    rows = list(cs.approvals.all())
    asks = [approval_rules.Ask(**a) for a in cs.asked or []]
    given = []
    for ask in asks:
        of = None if ask.group is None else approval._members(ask.group)
        given.append([r for r in rows if r.kind == ask.kind
                      and (of is None or r.user_id in of)])
    return approval.Standing(asks, given), False


def approval_json(request, cs, hidden: int) -> dict:
    """The approvals of a set for one reader."""
    user, people = request.user, people_now()
    now, live = _asked(cs)
    live = live and cs.state != ChangeSetState.CLOSED
    short = (approval.short_of(cs, now, user) if live and now.asks
             else [None] * len(now.asks))
    unseen = "You can't see every change in it." if hidden else ""

    def blocked(kind):
        return approval.why_not(user, cs.tenant, cs, kind, now if live else None) or unseen

    wants = {k: now.wants(k) for k in (TECHNICAL, BUSINESS)}
    return {
        "required": bool(now.asks),
        "met": now.met,
        # Some rules can tell only once it is reviewed.
        "later": now.later,
        # Why the reader can't give the technical approval; "" when they can.
        "blocked": blocked(TECHNICAL),
        "business": wants[BUSINESS],
        "business_blocked": blocked(BUSINESS) if wants[BUSINESS] else "",
        # Working on it, they need the rest of the buttons at hand.
        "worked": user.pk in approval.workers_of(cs),
        # The approvals the reader gave and can withdraw.
        "mine": sorted(set(cs.approvals.filter(user=user).values_list("kind", flat=True)))
        if cs.state in (ChangeSetState.SUBMITTED, ChangeSetState.APPROVED) else [],
        "may_send_back": live and not hidden and approval.may_send_back(user, cs),
        # What the reader looked at besides the changes; sent back with the
        # business approval.
        "plan": approval.plan_mark(cs),
        "missing": approval_rules.missing(cs) if live and wants[BUSINESS] else [],
        "outside": live and bool(now.asks) and cs.planned_from is not None and not (
            cs.planned_from <= timezone.now() <= cs.planned_to),
        "asks": [{
            "kind": ask.kind, "label": ApprovalKind(ask.kind).label, "people": ask.people,
            "group": ask.group_name,
            # A rule names sites and tags the reader may know nothing of.
            "why": ["An approval rule applies"] if hidden else ask.why,
            "given": [{"by": people.stored(r.user_name, r.user_id) or "somebody",
                       "by_id": people.id(r.user_id),
                       "at": r.created_at, "comment": r.comment} for r in given],
            # Nobody is left to give it: why, and what the reader can do.
            "stuck": stuck,
        } for ask, given, stuck in zip(now.asks, now.given, short, strict=True)],
    }


class ApprovalActions:
    """Mixed into the change set viewset."""

    @extend_schema(request=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="approve-business")
    def approve_business(self, request, pk=None):
        """The business approval: whether and when it goes live. ``{token,
        plan, comment}``: the review's token and ``approval.plan``, as the
        reader was shown them. Needs ``approve_business`` and view on every
        change; writes nothing live. A person's, never an API token's."""
        from .change_set_api import _review_again

        proposing.by_a_person(request)
        cs = self.get_object()
        _shown, hidden = access.visible_changes(request, cs.tenant, cs)
        if hidden:
            raise PermissionDenied(
                f"{cs.name} holds {hidden} change{'s' if hidden != 1 else ''} you can't see, "
                "so you can't approve it.")
        body = request.data if isinstance(request.data, dict) else {}
        try:
            approval.approve_business(
                cs.tenant, request.user, cs, token=str(body.get("token") or ""),
                plan=str(body.get("plan") or ""), comment=body.get("comment"))
        except engine.NotReviewed:
            return _review_again()
        return self._answer()

    @extend_schema(request=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="withdraw-approval")
    def withdraw_approval(self, request, pk=None):
        """The caller takes back the approval they gave, until it is merged.
        ``{comment}``: why, if they say so. A person's, never an API token's."""
        proposing.by_a_person(request)
        approval.take_back(request.user, self.get_object(), _body(request).get("comment"))
        return self._answer()

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="activity")
    def activity(self, request, pk=None):
        """What happened to the set, who was told and what people wrote, latest
        first."""
        return Response({"results": activity.lines(request, self.get_object())})

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="comments")
    def comment(self, request, pk=None):
        """``{text, change}``: write a comment, on one change when named. Anybody
        who can see the set, in every state; a person, never an API token."""
        proposing.by_a_person(request)
        body = _body(request)
        with transaction.atomic():
            made = activity.add_comment(
                request, self.get_object(), body.get("text"), body.get("change"))
        return Response({"id": str(made.pk)}, status=201)

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"],
            url_path=r"comments/(?P<comment_id>[0-9a-f-]{36})/edit")
    def edit_comment(self, request, pk=None, comment_id=None):
        """``{text}``: only its writer, for an hour."""
        proposing.by_a_person(request)
        with transaction.atomic():
            activity.edit_comment(
                request, self.get_object(), _uuid(comment_id), _body(request).get("text"))
        return Response({"id": comment_id})

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"],
            url_path=r"comments/(?P<comment_id>[0-9a-f-]{36})/delete")
    def delete_comment(self, request, pk=None, comment_id=None):
        """Only its writer, for an hour."""
        proposing.by_a_person(request)
        with transaction.atomic():
            activity.delete_comment(request, self.get_object(), _uuid(comment_id))
        return Response({"id": comment_id})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="mentions")
    def mentions(self, request, pk=None):
        """``?search=``: the first few people who can see the set, to name in a
        comment."""
        return Response({"results": activity.people_to_name(
            request.user, self.get_object(), request.query_params.get("search"))})

    def _waiting(self, request):
        """The sets that wait for the reader, all of whose changes they see."""
        tenant = self._tenant_or_403()
        sets = access.fence(
            ChangeSet.objects.filter(tenant=tenant).select_related("tenant"),
            request.user, tenant)
        return [cs for cs in approval.waiting_for(request.user, tenant, sets)
                if not access.visible_changes(request, tenant, cs)[1]]

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="waiting")
    def waiting(self, request):
        """How many change sets wait for the caller's approval, and whether
        they approve at all."""
        tenant = self._tenant_or_403()
        found = self._waiting(request)
        return Response({
            "count": len(found), "ids": [str(cs.pk) for cs in found],
            "approves": self._decides(request, tenant)})

    @staticmethod
    def _decides(request, tenant) -> bool:
        return any(rbac.has_action(request.user, tenant, access.SLUG, verb)
                   for verb in approval.VERB.values())

    def _narrow(self, request, qs):
        """``?waiting=me`` and ``?without_approval=1`` of the list."""
        params = request.query_params
        if params.get("waiting") == "me":
            return qs.filter(pk__in=[cs.pk for cs in self._waiting(request)])
        if params.get("without_approval"):
            if not self._decides(request, self._tenant_or_403()):
                raise PermissionDenied("You need the right to approve change sets.")
            since = timezone.now() - timedelta(days=WITHOUT_DAYS)
            return qs.filter(
                state=ChangeSetState.MERGED, merged_at__gte=since,
                events__kind=ChangeSetEvent.Kind.MERGED_UNAPPROVED).distinct()
        return None

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path="report")
    def report(self, request, pk=None):
        """The set as a PDF: what it does, who asked, who approved it and when,
        with their comments and the rules that applied."""
        return report_pdf(request, self.get_object())


def _body(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


def _uuid(raw):
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise NotFound("That comment is gone.") from None


_DID = {PlannedChangeKind.CREATE: "Add", PlannedChangeKind.RESTORE: "Bring back",
        PlannedChangeKind.UPDATE: "Change", PlannedChangeKind.DELETE: "Delete"}


# ─── The report ──────────────────────────────────────────────────────────────

def _table(head, body, widths) -> str:
    cols = "".join(f"<col style='width:{w}%'>" for w in widths)
    ths = "".join(f"<th>{escape(h)}</th>" for h in head)
    trs = "".join("<tr>" + "".join(f"<td>{escape(str(c or '-'))}</td>" for c in row) + "</tr>"
                  for row in body)
    return f"<table class='grid'><colgroup>{cols}</colgroup><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>"


def report_pdf(request, cs):
    from api import object_report as rep
    from api.drawing_pdf import (
        RenderTimeout,
        deliver,
        detail,
        file_name,
        reader_now,
        reader_zone,
        render_guarded,
        run_with_deadline,
        stamp,
    )
    from api.reports.engine import ReportContext, document_html
    from api.reports.marking import marking_for

    from .change_set_api import change_row

    tenant, people = cs.tenant, people_now()
    zone = reader_zone(request.user, tenant)
    generated = reader_now(request.user, tenant)

    def at(when):
        return stamp(when.astimezone(zone)) if when else ""

    rows, hidden = access.visible_changes(request, tenant, cs)
    now, _live = _asked(cs)
    where = sites_of(request, cs, rows)
    facts = [
        ("Status", "Undone" if cs.undone_at else cs.get_state_display()),
        ("Prepared by", (people.username(cs.created_by) or "somebody") + (
            f" through {engine.PROPOSED_THROUGH.get(cs.proposer_kind, '')}{cs.proposer_name}"
            if cs.proposer_kind else "")),
        ("Merged", f"{at(cs.merged_at)} by {people.username(cs.merged_by) or 'somebody'}"
         if cs.merged_at else ""),
        ("Generated", stamp(generated)),
    ]
    plan = [
        ("What it does", " ".join(plainly(cs, rows, where)) or "No changes"),
        ("Sites", ", ".join([*where["names"], *(["Shared data"] if where["shared"] else [])])),
        ("Reason", cs.description),
        ("Risk", ChangeSetRisk(cs.risk).label if cs.risk else ""),
        ("Planned time", f"{at(cs.planned_from)} to {at(cs.planned_to)}"
         if cs.planned_from else ""),
        ("Expected impact", cs.impact),
        ("Rollback plan", cs.rollback),
        ("Change number", " ".join(x for x in (cs.change_number, cs.change_url) if x)),
    ]
    parts = [f"<section class='summary'><h2>The change</h2>"
             f"{_table(['', ''], [p for p in plan if p[1]], (20, 80))}</section>"]
    asked = [[ApprovalKind(a.kind).label, a.people, a.group_name or "Anybody with the right",
              "An approval rule applies" if hidden else "; ".join(a.why),
              ", ".join(people.stored(r.user_name, r.user_id) or "somebody" for r in given)]
             for a, given in zip(now.asks, now.given, strict=True)]
    parts.append("<section class='list'><h2>Approvals it needed</h2>" + (
        _table(["Approval", "People", "From", "Why", "Approved by"], asked,
               (12, 8, 24, 36, 20)) if asked
        else "<p>No rule asked for approval.</p>") + "</section>")
    parts.append("<section class='list'><h2>What happened</h2>" + _table(
        ["When", "What", "By", "Details"],
        [[at(s["at"]), s["label"], (s["by"] or {}).get("display_name"), activity.in_a_line(s)]
         for s in reversed(activity.lines(request, cs))],
        (20, 18, 16, 46)) + "</section>")
    lines = []
    for pc in rows[:rep.MAX_TOTAL_ROWS]:
        row = change_row(pc)
        said = "; ".join(f"{d['label']}: {d['to'] or 'empty'}" if not d["from"] else
                         f"{d['label']}: {d['from']} to {d['to'] or 'empty'}"
                         for d in row["display"])
        lines.append([_DID[pc.kind], row["type_label"], row["name"], said[:600]])
    more = f"<p>{hidden} more the reader can't see.</p>" if hidden else ""
    parts.append("<section class='list'><h2>Changes</h2>"
                 f"{_table(['Change', 'Type', 'Object', 'What'], lines, (11, 13, 24, 52))}{more}</section>")
    if rep.estimate_seconds(len(lines) * 4) > rep.RENDER_BUDGET:
        parts.pop()
        parts.append(f"<section class='list'><h2>Changes</h2><p>{len(lines):,} changes, too "
                     "many to print. They are on the change set's page.</p></section>")
    marking = marking_for(request, tenant, {})
    ctx = ReportContext(title=cs.name, tenant=tenant.name, generated=generated,
                        paper="a4", orientation="portrait", marking=marking)
    html = document_html(ctx, rep._header_html(cs.name, facts) + "".join(parts))
    try:
        out = render_guarded(
            request, "", sanitize=lambda _t: b"",
            render=lambda _s: run_with_deadline(
                _render, b"", timeout=rep.RENDER_TIMEOUT, html=html))
    except RenderTimeout:
        return detail(rep._RENDER_STOPPED, 503)
    if isinstance(out, Response):
        return out
    return deliver(request, out, name=file_name(cs.name, generated, "change-set"),
                   key="", link=lambda _t: "", label="Change set report")


def _render(_svg: bytes, *, html: str) -> bytes:
    from api.reports.engine import render

    return render(html)
