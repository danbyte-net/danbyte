"""Named dashboards - serializer, viewset and the home-dashboard pick.

Like saved views: any tenant member may make one, only its owner changes it,
and sharing is a visibility setting. A dashboard holds a layout and a scope;
the data behind each widget is fetched with the viewer's own permissions, so
sharing a board never widens what anyone can see.

The built-in ones (``core.builtin_dashboards``) answer at the same addresses
under their name instead of an id: read and duplicate, never changed.

``home`` is the dashboard ``/`` opens: the person's own choice or own saved
layout, then their group's starting dashboard, else null - the tenant's default
layout, then the built-in one. One that is gone or that they may not see is
passed over for the next in that order.
"""
from __future__ import annotations

import uuid

from django.contrib.auth.models import Group
from django.db.models import Q
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.bulk_delete import SafeBulkDeleteMixin
from api.views import _get_active_tenant
from auth_api.dashboard_prefs import HOME_PREF, TABLE_ID, clean_layout
from auth_api.people_scope import PersonName

from .builtin_dashboards import BUILT_IN
from .models import Dashboard

SCOPE_KEYS = ("site", "region", "role", "device_type", "tag", "sla")
REFRESH_CHOICES = (0, 30, 60, 300, 900)


def visible_to(user, tenant):
    """The tenant's named dashboards ``user`` may see."""
    return Dashboard.objects.filter(tenant=tenant).filter(
        Q(owner=user)
        | Q(visibility="tenant")
        | Q(visibility="groups", groups__in=user.groups.all())
    ).distinct()


# ─── A group's starting dashboard (auth_api.GroupStartDashboard) ─────────────

def _shared_with_group(tenant, group):
    """The tenant's named dashboards every member of ``group`` may see; None
    is a group not made yet."""
    shared = Q(visibility="tenant")
    if group is not None:
        shared |= Q(visibility="groups", groups=group)
    return Dashboard.objects.filter(tenant=tenant).filter(shared).distinct()


def group_start_options(tenant, group) -> list[dict]:
    return [{"id": b.key, "name": b.name, "built_in": True} for b in BUILT_IN.values()] + [
        {"id": str(pk), "name": name, "built_in": False}
        for pk, name in _shared_with_group(tenant, group).order_by("name").values_list(
            "pk", "name")
    ]


def resolve_group_start(tenant, group, value: str) -> dict | None:
    """The fields that store ``value`` as the group's choice, or None when it
    names no dashboard the group can see in ``tenant``."""
    if value in BUILT_IN:
        return {"built_in": value, "dashboard": None}
    try:
        pk = uuid.UUID(value)
    except ValueError:
        return None
    board = _shared_with_group(tenant, group).filter(pk=pk).first()
    return {"built_in": "", "dashboard": board} if board else None


def group_start_value(tenant, group) -> str | None:
    """The group's choice in ``tenant`` while the group can see it."""
    row = group.start_dashboards.filter(tenant=tenant).first()
    if row is None:
        return None
    value = row.built_in or str(row.dashboard_id)
    return value if resolve_group_start(tenant, group, value) else None


def _group_start_for(user, tenant) -> str | None:
    """Where ``user``'s groups start them: the first group by name whose
    choice they may open."""
    from auth_api.models import GroupStartDashboard

    for row in GroupStartDashboard.objects.filter(
        tenant=tenant, group__in=user.groups.all()
    ).select_related("group").order_by("group__name"):
        if row.built_in:
            built_in = BUILT_IN.get(row.built_in)
            if built_in and built_in.offered(user, tenant):
                return built_in.key
        elif _shared_with_group(tenant, row.group).filter(pk=row.dashboard_id).exists():
            return str(row.dashboard_id)
    return None


def home_for(user, tenant) -> dict:
    """``id``: the dashboard ``/`` opens, null for a layout of their own or the
    default. ``source``: ``own`` or ``group``, who chose that; null is nobody."""
    from auth_api.models import UserPreference

    rows = {r.table_id: r.data for r in UserPreference.objects.filter(
        user=user, tenant=tenant, table_id__in=(HOME_PREF, TABLE_ID))}
    if HOME_PREF in rows:
        want = (rows[HOME_PREF] or {}).get("id")
        if want is None:
            return {"id": None, "source": "own"}
        if want in BUILT_IN:
            if BUILT_IN[want].offered(user, tenant):
                return {"id": want, "source": "own"}
        elif visible_to(user, tenant).filter(pk=want).exists():
            return {"id": want, "source": "own"}
    if TABLE_ID in rows:
        return {"id": None, "source": "own"}
    start = _group_start_for(user, tenant)
    return {"id": start, "source": "group" if start else None}


class DashboardSerializer(serializers.ModelSerializer):
    owner_name = PersonName(source="owner")
    groups = serializers.PrimaryKeyRelatedField(
        queryset=Group.objects.all(), many=True, required=False
    )
    mine = serializers.SerializerMethodField()
    built_in = serializers.SerializerMethodField()

    class Meta:
        model = Dashboard
        fields = [
            "id", "name", "description", "owner_name", "mine", "built_in",
            "visibility", "groups",
            "layout", "scope", "frame", "refresh_seconds", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_mine(self, obj) -> bool:
        request = self.context.get("request")
        return bool(request and obj.owner_id == request.user.id)

    def get_built_in(self, obj) -> bool:
        return False

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Give the dashboard a name.")
        return value

    def validate_layout(self, value):
        if value in (None, {}):
            return {"v": 2, "items": []}
        try:
            return clean_layout(value)
        except ValueError as e:
            raise serializers.ValidationError(str(e)) from None

    def validate_scope(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Expected {dimension: [ids]}.")
        out = {}
        for key, vals in value.items():
            if key not in SCOPE_KEYS:
                raise serializers.ValidationError(f"«{key}»: one of {', '.join(SCOPE_KEYS)}.")
            if not isinstance(vals, list) or len(vals) > 200:
                raise serializers.ValidationError(f"«{key}»: a list of up to 200.")
            clean = []
            for v in vals:
                v = str(v).strip()
                if key != "tag":
                    try:
                        v = str(uuid.UUID(v))
                    except ValueError:
                        raise serializers.ValidationError(f"«{key}»: «{v}» is not an id.") from None
                if v:
                    clean.append(v)
            if clean:
                out[key] = clean
        return out

    def validate_refresh_seconds(self, value):
        if value not in REFRESH_CHOICES:
            raise serializers.ValidationError(
                f"One of {', '.join(str(c) for c in REFRESH_CHOICES)}."
            )
        return value

    def validate_groups(self, groups):
        # Share only with groups the caller is in, unless they manage users:
        # otherwise a board could be pushed onto strangers' lists.
        request = self.context.get("request")
        if request is None or request.user.is_superuser:
            return groups
        from auth_api.permissions import can_manage_admin

        if can_manage_admin(request.user, _get_active_tenant(request)):
            return groups
        own = set(request.user.groups.values_list("pk", flat=True))
        for g in groups:
            if g.pk not in own:
                raise serializers.ValidationError(f"You are not in «{g.name}».")
        return groups


class DashboardViewSet(SafeBulkDeleteMixin, viewsets.ModelViewSet):
    """Mine, the tenant's, and those shared with a group I am in.

    ``bulk-delete`` takes the caller's own boards; one shared with them by
    someone else stays, with the single delete's reason. The list's
    ``built_in`` holds the built-in ones the caller is offered, beside
    ``results``."""

    serializer_class = DashboardSerializer
    permission_classes = [IsAuthenticated]
    # Dashboards are not an RBAC type - ownership gates the delete - but every
    # bulk delete declares its verb.
    rbac_action_map = {"bulk_delete": "delete"}

    def bulk_blocker(self, obj):
        if obj.owner_id != self.request.user.id:
            return "Belongs to someone else."
        return None

    def _tenant(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            raise PermissionDenied("No active tenant.")
        return tenant

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Dashboard.objects.none()
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return Dashboard.objects.none()
        return (
            visible_to(self.request.user, tenant)
            .select_related("owner")
            .prefetch_related("groups")
            .order_by("name")
        )

    def _built_in(self):
        """The built-in dashboard this request names, or None. One the caller
        is not offered does not exist."""
        board = BUILT_IN.get(self.kwargs.get("pk"))
        if board is not None and not board.offered(self.request.user, self._tenant()):
            raise NotFound()
        return board

    def get_object(self):
        if self._built_in() is not None:
            raise PermissionDenied("Built-in dashboards can't be changed; duplicate it instead.")
        return super().get_object()

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        tenant = _get_active_tenant(request)
        response.data["built_in"] = [
            b.payload() for b in BUILT_IN.values() if tenant and b.offered(request.user, tenant)
        ]
        return response

    def retrieve(self, request, *args, **kwargs):
        board = self._built_in()
        return Response(board.payload()) if board else super().retrieve(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(tenant=self._tenant(), owner=self.request.user)

    def _mine_or_403(self, instance):
        if instance.owner_id != self.request.user.id:
            raise PermissionDenied("This dashboard belongs to someone else; duplicate it to change it.")

    def perform_update(self, serializer):
        self._mine_or_403(serializer.instance)
        serializer.save(tenant=serializer.instance.tenant, owner=serializer.instance.owner)

    def perform_destroy(self, instance):
        self._mine_or_403(instance)
        instance.delete()

    @action(detail=True, methods=["post"])
    def duplicate(self, request, pk=None):
        """A private copy owned by the caller - how a shared board is changed."""
        built_in = self._built_in()
        src = built_in or self.get_object()
        kept = {} if built_in else {"description": src.description, "scope": src.scope}
        copy = Dashboard.objects.create(
            tenant=self._tenant(), owner=request.user, name=f"{src.name} (copy)"[:120],
            layout=src.layout, frame=src.frame, refresh_seconds=src.refresh_seconds, **kept,
        )
        return Response(self.get_serializer(copy).data, status=201)

    @action(detail=False, methods=["get"], url_path="share-groups")
    def share_groups(self, request):
        """The groups the caller may share a dashboard with: their own, or
        every group for someone who manages users."""
        from auth_api.permissions import can_manage_admin

        tenant = self._tenant()
        if request.user.is_superuser or can_manage_admin(request.user, tenant):
            qs = Group.objects.all()
        else:
            qs = request.user.groups.all()
        return Response([{"id": g.pk, "name": g.name} for g in qs.order_by("name")])

    @action(detail=False, methods=["get", "put"])
    def home(self, request):
        """The dashboard ``/`` opens for this user (:func:`home_for`). PUT
        ``{id}`` chooses one; null is their own layout."""
        from auth_api.models import UserPreference

        tenant = self._tenant()
        if request.method == "PUT":
            want = request.data.get("id")
            if want is not None:
                if isinstance(want, str) and want in BUILT_IN:
                    seen = BUILT_IN[want].offered(request.user, tenant)
                else:
                    try:
                        want = str(uuid.UUID(str(want)))
                    except ValueError:
                        raise ValidationError({"id": "Not a dashboard id."}) from None
                    seen = self.get_queryset().filter(pk=want).exists()
                if not seen:
                    raise PermissionDenied("No such dashboard for you.")
            UserPreference.objects.update_or_create(
                user=request.user, tenant=tenant, table_id=HOME_PREF,
                defaults={"data": {"id": want}},
            )
        return Response(home_for(request.user, tenant))
