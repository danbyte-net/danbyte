"""Admin API for Users, Groups and Object permissions (the RBAC surface).

These are global (not tenant-scoped) objects; access is gated by
`RBACObjectPermission` over the `user` / `group` / `objectpermission` object
types - so only Administrators (or a custom grant) can manage them. Superusers
bypass, as everywhere.
"""
from __future__ import annotations

from django.contrib.auth.models import Group, User
from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers, status, viewsets, validators
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.bulk_delete import MAX_IDS, SafeBulkDeleteMixin, int_bulk_ids
from api.bulk_edit import BulkEditMixin, BulkEditSpec
from api.edit_version import EditVersionMixin
from core.json_body import ints_of, uuids_of
from core.json_fields import JSONObjectField, JSONObjectsField

from . import limits, superuser_guard
from .drf import DeploymentAdminForWrites, RBACObjectPermission
from .models import GroupProfile, GroupStartDashboard, ObjectPermission, UserProfile
from .permissions import can_manage_deployment, user_tenants
from .object_types import (
    ACCESS_TYPES,
    ACTIONS,
    NAMED_ONLY_VERBS,
    PERSONAL_TYPES,
    registry_payload,
)


# ─── Users ───────────────────────────────────────────────────────────────────
_SIMILARITY_ATTRS = ("username", "first_name", "last_name", "email")


def _check_password(password, instance, attrs) -> None:
    """Run ``AUTH_PASSWORD_VALIDATORS`` on an admin-chosen password, as the
    set-password link does (#489). The validators see the account as it will
    be after this write, so a password like the new username is refused too."""
    from django.contrib.auth import password_validation
    from django.core.exceptions import ValidationError as DjangoValidationError

    probe = User(
        **{
            k: attrs.get(k, getattr(instance, k, "") if instance is not None else "")
            for k in _SIMILARITY_ATTRS
        }
    )
    try:
        password_validation.validate_password(password, probe)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"password": list(exc.messages)}) from exc


class UserSerializer(serializers.ModelSerializer):
    # Django's default username charset plus "#": Entra external accounts are
    # provisioned as "user_domain#EXT#@tenant.onmicrosoft.com", and the stock
    # validator made every EDIT of such a user 400 on a field nobody touched
    # (the account itself was created past validators by SSO JIT).
    username = serializers.RegexField(
        regex=r"^[\w.@+#-]+\Z",
        max_length=150,
        validators=[
            validators.UniqueValidator(
                queryset=User.objects.all(),
                message="A user with that username already exists.",
            )
        ],
        error_messages={
            "invalid": "Enter a valid username: letters, digits and "
                       "@/./+/-/_/# only.",
        },
    )
    groups = serializers.SerializerMethodField()
    tenants = serializers.SerializerMethodField()
    auth_source = serializers.SerializerMethodField()
    require_mfa = serializers.SerializerMethodField()
    mfa_active = serializers.SerializerMethodField()
    avatar = serializers.SerializerMethodField()
    #: Through a permission, so not the superuser flag (auth_api.superuser_guard).
    can_make_superusers = serializers.SerializerMethodField()

    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    # Kept on the profile, for the overwrite check (api.edit_version).
    version_extra = {
        "tenant_ids": lambda u: sorted(str(t.pk) for t in u.profile.tenants.all())
        if hasattr(u, "profile") else [],
        "set_auth_source": lambda u: getattr(getattr(u, "profile", None), "auth_source", None),
        "set_require_mfa": lambda u: getattr(getattr(u, "profile", None), "require_mfa", None),
    }
    version_extra_sent = {"tenant_ids": lambda ids: sorted(str(i) for i in ids or [])}

    # When True (and no password is given), email the user a link to set their
    # own password instead of the admin choosing one - GDPR-friendly: the admin
    # never handles the credential.
    send_invite = serializers.BooleanField(write_only=True, required=False)
    group_ids = serializers.PrimaryKeyRelatedField(
        source="groups", queryset=Group.objects.all(),
        many=True, write_only=True, required=False,
    )
    tenant_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False
    )
    # profile-backed writeable fields
    set_auth_source = serializers.ChoiceField(
        # All three model choices - the form round-trips an SSO user's value,
        # so rejecting "sso" made every edit of an SSO account 400 (#69).
        choices=["local", "ldap", "sso"], write_only=True, required=False
    )
    set_require_mfa = serializers.BooleanField(write_only=True, required=False)
    # One-click site scoping: {role: "editor"|"viewer", site_ids: [...],
    # silo?: bool}. Assembles the ObjectPermission combo in the active tenant
    # so an admin doesn't hand-build permissions for a local-IT user.
    site_role = JSONObjectField(write_only=True, required=False)

    def get_groups(self, obj):
        return [{"id": g.id, "name": g.name} for g in obj.groups.all()]

    def _profile(self, obj):
        return getattr(obj, "profile", None)

    def get_avatar(self, obj) -> dict | None:
        from .avatars import avatar_for

        return avatar_for(obj)

    def get_can_make_superusers(self, obj) -> bool:
        if "_holders" not in self.context:  # once for a whole list
            self.context["_holders"] = set(
                superuser_guard.holders().values_list("pk", flat=True))
        return obj.pk in self.context["_holders"]

    def get_tenants(self, obj):
        p = self._profile(obj)
        return (
            [{"id": str(t.id), "name": t.name} for t in p.tenants.all()] if p else []
        )

    def get_auth_source(self, obj):
        p = self._profile(obj)
        return p.auth_source if p else "local"

    def get_require_mfa(self, obj):
        p = self._profile(obj)
        return bool(p and p.require_mfa)

    def get_mfa_active(self, obj):
        p = self._profile(obj)
        return bool(p and (p.mfa_totp_confirmed or (p.require_mfa and p.mfa_email)))

    def _apply_profile(self, user, validated):
        prof, _ = UserProfile.objects.get_or_create(user=user)
        tenant_ids = validated.pop("tenant_ids", None)
        src = validated.pop("set_auth_source", None)
        mfa = validated.pop("set_require_mfa", None)
        if src is not None:
            prof.auth_source = src
        if mfa is not None:
            prof.require_mfa = mfa
        prof.save()
        if tenant_ids is not None:
            from core.models import Tenant

            prof.tenants.set(Tenant.objects.filter(id__in=tenant_ids))

    def validate(self, attrs):
        # On create, an admin must either set a password, request an emailed
        # invite, or pick LDAP (the directory holds the credential). An invite
        # needs somewhere to send the link.
        if self.instance is None:
            pwd = attrs.get("password")
            invite = attrs.get("send_invite")
            ldap = attrs.get("set_auth_source") == "ldap"
            if not pwd and invite and not attrs.get("email"):
                raise serializers.ValidationError(
                    {"email": "An email address is required to send an invite."}
                )
            if not pwd and not invite and not ldap:
                raise serializers.ValidationError(
                    {"password": "Set a password or choose to email an invite."}
                )
        if attrs.get("send_invite") and attrs.get("email", getattr(self.instance, "email", "")):
            from .login_api import NoAddress, link_base

            try:
                link_base(self.context.get("request"))
            except NoAddress as exc:
                raise serializers.ValidationError({"send_invite": str(exc)}) from None
        pwd = attrs.get("password")
        if pwd:
            _check_password(pwd, self.instance, attrs)
        # Only a superuser - or a holder of the ``grant_superuser`` capability
        # verb on an UNSCOPED grant - may set the superuser/staff flags.
        # Otherwise any user-admin (RBAC `change` on `user`) could PATCH their
        # own account to Django superuser and bypass all RBAC. Strip the flags
        # for other actors rather than erroring, so the rest of the edit still
        # applies.
        from .permissions import can_grant_superuser

        request = self.context.get("request")
        actor = getattr(request, "user", None)
        if actor is None or not can_grant_superuser(actor):
            attrs.pop("is_superuser", None)
            attrs.pop("is_staff", None)
            self._keep_power(attrs)
        return attrs

    def _keep_power(self, attrs):
        """Refuse what gives this user, or somebody else through their account,
        the right to make superusers."""
        user = self.instance
        problems = superuser_guard.account_problems(user, attrs) if user is not None else {}
        if "groups" in attrs:
            had = set(user.groups.values_list("pk", flat=True)) if user is not None else set()
            names = superuser_guard.new_strong_groups(attrs["groups"], had)
            if names:
                problems["group_ids"] = [superuser_guard.group_refused(names)]
        if problems:
            raise serializers.ValidationError(problems)

    @transaction.atomic
    def create(self, validated):
        pwd = validated.pop("password", None)
        invite = validated.pop("send_invite", False)
        groups = validated.pop("groups", None)
        site_role = validated.pop("site_role", None)
        profile_writes = {
            k: validated.pop(k)
            for k in ("tenant_ids", "set_auth_source", "set_require_mfa")
            if k in validated
        }
        user = User(**validated)
        if pwd:
            user.set_password(pwd)
        else:
            # No admin-chosen password: the account can't log in until the user
            # follows an invite link (or LDAP authenticates them).
            user.set_unusable_password()
        user.save()
        if groups is not None:
            user.groups.set(groups)
        self._apply_profile(user, profile_writes)
        _apply_site_role(self.context.get("request"), site_role, user_ids=[user.id])

        # A set-password link is refused for a disabled account (#322), so
        # none is sent to one.
        if not pwd and invite and user.email and user.is_active:
            from .login_api import send_invite_email

            request = self.context.get("request")
            if request is not None:
                send_invite_email(request, user)
        return user

    def update(self, user, validated):
        pwd = validated.pop("password", None)
        invite = validated.pop("send_invite", False)
        groups = validated.pop("groups", None)
        profile_writes = {
            k: validated.pop(k)
            for k in ("tenant_ids", "set_auth_source", "set_require_mfa")
            if k in validated
        }
        for k, v in validated.items():
            setattr(user, k, v)
        if pwd:
            user.set_password(pwd)
        user.save()
        if groups is not None:
            user.groups.set(groups)
        self._apply_profile(user, profile_writes)

        # On edit, `send_invite` doubles as "email a password-reset link".
        # Not to a disabled account: the link would be refused (#322).
        if invite and user.email and user.is_active:
            from .login_api import send_invite_email

            request = self.context.get("request")
            if request is not None:
                send_invite_email(request, user)
        return user

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "first_name", "last_name",
            "is_active", "is_superuser", "is_staff", "last_login", "date_joined",
            "groups", "tenants", "auth_source", "require_mfa", "mfa_active",
            "avatar", "can_make_superusers", "password", "send_invite", "group_ids", "tenant_ids",
            "set_auth_source", "set_require_mfa", "site_role",
        ]
        read_only_fields = ["id", "last_login", "date_joined"]


class _AccessBulkMixin(SafeBulkDeleteMixin):
    """Bulk select on the deployment-wide access lists. Their writes are
    deployment-admin only (``DeploymentAdminForWrites``), and their rows have
    no site to keep a write inside."""

    rbac_action_map = dict(BulkEditMixin.rbac_action_map)

    def _assert_bulk_write_in_site_scope(self, pks, action="change"):
        """Users, groups and permissions have no site."""


class UserViewSet(_AccessBulkMixin, BulkEditMixin, EditVersionMixin, viewsets.ModelViewSet):
    """``bulk-update`` turns accounts on and off (``is_active`` only);
    ``bulk-delete`` deletes them. Both keep the rows
    :func:`auth_api.bulk_guards.user_blockers` names: your own account, a
    superuser's unless you are one, and the last active superuser."""

    queryset = User.objects.all().prefetch_related("groups", "profile__tenants").order_by("username")
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, RBACObjectPermission, DeploymentAdminForWrites]
    bulk_edit = BulkEditSpec(fields=("is_active",), tags=False)

    def _bulk_ids(self, request):
        return int_bulk_ids(request, MAX_IDS)

    def bulk_blockers(self, rows):
        from .bulk_guards import user_blockers

        return {**user_blockers(self.request.user, rows), **super().bulk_blockers(rows)}

    def check_bulk_rows(self, rows, updates):
        """Switching accounts off refuses what a delete keeps, naming the
        account; a superuser's needs a superuser, as a single edit."""
        from rest_framework.exceptions import PermissionDenied, ValidationError

        from .bulk_guards import SUPERUSER_TARGET, user_blockers

        if updates.get("is_active") is not False:
            if any(u.is_superuser for u in rows) and not self.request.user.is_superuser:
                raise PermissionDenied(SUPERUSER_TARGET)
            if not superuser_guard.may_give(self.request.user):
                off = [u.pk for u in rows if not u.is_active]
                kept = superuser_guard.holders().filter(pk__in=off).first()
                if kept is not None:
                    raise ValidationError(
                        {"is_active": f"{kept.username}: {superuser_guard.ACCOUNT_REFUSED}"})
            return
        for pk, why in user_blockers(self.request.user, rows).items():
            name = next(u.username for u in rows if u.pk == pk)
            if why == SUPERUSER_TARGET:
                raise PermissionDenied(why)
            raise ValidationError({"is_active": f"{name}: {why}"})

    def get_queryset(self):
        qs = super().get_queryset()
        # Non-deployment admins may only see users who share one of their
        # tenants - a tenant-scoped `view-user` grant must not enumerate every
        # username/email in the deployment (issue #59+ cross-tenant read).
        u = getattr(self.request, "user", None)
        if u is not None and not (u.is_superuser or can_manage_deployment(u)):
            qs = qs.filter(profile__tenants__in=user_tenants(u)).distinct()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(username__icontains=s) | qs.filter(email__icontains=s)
        return qs

    #: The only keys a grant_superuser holder may send at a superuser target.
    #: Anything else on that target stays superuser-only, or the password-reset
    #: takeover this guard exists for comes back through the new verb.
    _FLAG_ONLY = {"is_superuser", "is_staff"}

    def _forbid_superuser_target(self, obj, *, flags_only_ok: bool = False):
        """A non-superuser deployment admin must not modify a superuser account.

        UserSerializer.validate() strips is_superuser/is_staff so a deployment
        admin can't promote *itself*, but nothing stopped it from resetting an
        existing superuser's password/email (then logging in as them) and
        bypassing all RBAC. Guard every write path (update/delete/send-reset)
        against a superuser target unless the actor is itself a superuser.

        ``flags_only_ok``: a ``grant_superuser`` holder may pass, but only when
        the request body touches nothing beyond the flags themselves - that is
        what lets the verb REVOKE superuser without also inheriting the power
        to reset a superuser's password.
        """
        from rest_framework.exceptions import PermissionDenied

        from .permissions import can_grant_superuser

        actor = getattr(self.request, "user", None)
        if not getattr(obj, "is_superuser", False):
            return
        if actor is not None and actor.is_superuser:
            return
        if (
            flags_only_ok
            and actor is not None
            and can_grant_superuser(actor)
            and set((self.request.data or {}).keys()) <= self._FLAG_ONLY
        ):
            return
        raise PermissionDenied(
            "Only a superuser may modify a superuser account."
        )

    def _forbid_lockout(self, obj):
        """A single switch-off refuses what the bulk one refuses: your own
        account, and the last active superuser."""
        from rest_framework.exceptions import ValidationError

        from .bulk_guards import user_blockers

        data = self.request.data if isinstance(self.request.data, dict) else {}
        if "is_active" not in data or data["is_active"] not in (False, "false", "False"):
            return
        why = user_blockers(self.request.user, [obj]).get(obj.pk)
        if why is not None:
            raise ValidationError({"is_active": why})

    def update(self, request, *args, **kwargs):
        obj = self.get_object()
        self._forbid_superuser_target(obj, flags_only_ok=True)
        self._forbid_lockout(obj)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        obj = self.get_object()
        self._forbid_superuser_target(obj, flags_only_ok=True)
        self._forbid_lockout(obj)
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        from .bulk_guards import user_blockers

        obj = self.get_object()
        self._forbid_superuser_target(obj)
        why = user_blockers(request.user, [obj]).get(obj.pk)
        if why is not None:
            return Response({"detail": why}, status=status.HTTP_409_CONFLICT)
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["delete"], url_path="avatar")
    def remove_avatar(self, request, pk=None):
        """Remove this person's picture; they fall back to initials. Setting
        someone else's picture is not offered: only the person uploads."""
        from .avatars import avatar_for, clear_picture
        from .models import UserProfile

        user = self.get_object()
        self._forbid_superuser_target(user)
        profile = UserProfile.objects.filter(user=user).first()
        if profile is not None:
            had = bool(profile.avatar)
            clear_picture(profile)
            user.profile = profile
            if had:
                from audit import access

                access.note(access.USER, user, "picture", "removed")
        return Response(avatar_for(user))

    @action(detail=True, methods=["post"], url_path="send-reset")
    def send_reset(self, request, pk=None):
        """Email this user a set/reset-password link. Does **not** change or
        clear their current password - it only sends the email; the password
        changes only when the user follows the link and chooses a new one.
        """
        user = self.get_object()
        self._forbid_superuser_target(user)
        if superuser_guard.is_holder(user) and not superuser_guard.may_give(request.user):
            return Response({"detail": superuser_guard.ACCOUNT_REFUSED},
                            status=status.HTTP_403_FORBIDDEN)
        if not user.email:
            return Response(
                {"detail": "This user has no email address to send a link to."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not user.is_active:
            return Response(
                {"detail": "This account is disabled - enable it before sending "
                           "a link."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from .login_api import NoAddress, send_invite_email

        try:
            send_invite_email(request, user)
        except NoAddress as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"ok": True, "email": user.email})


# ─── Groups ──────────────────────────────────────────────────────────────────
class GroupSerializer(serializers.ModelSerializer):
    description = serializers.SerializerMethodField()
    built_in = serializers.SerializerMethodField()
    user_count = serializers.SerializerMethodField()
    permission_count = serializers.SerializerMethodField()
    #: Its members can make superusers (auth_api.superuser_guard).
    can_make_superusers = serializers.SerializerMethodField()
    set_description = serializers.CharField(write_only=True, required=False, allow_blank=True)
    version_extra = {
        "set_description": lambda g: getattr(getattr(g, "profile", None), "description", None),
    }
    # Same one-click site scoping as the user serializer - scopes the whole
    # group to a site (everyone in it becomes site editors/viewers).
    site_role = JSONObjectField(write_only=True, required=False)
    # Where members start in the active tenant: a dashboard id, "sites" for the
    # built-in one, null for none. Read it at ``start-dashboards``.
    start_dashboard = serializers.CharField(write_only=True, required=False, allow_null=True)

    def validate_start_dashboard(self, value):
        from api.views import _get_active_tenant
        from core.dashboards import resolve_group_start

        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request else None
        if tenant is None:
            raise serializers.ValidationError("No active tenant.")
        if value is None:
            return {"tenant": tenant, "to": None}
        to = resolve_group_start(tenant, self.instance, value)
        if to is None:
            raise serializers.ValidationError("Not a dashboard this group can see.")
        return {"tenant": tenant, "to": to}

    def _set_start(self, group, start):
        if start is None:  # not sent
            return
        if start["to"] is None:
            GroupStartDashboard.objects.filter(group=group, tenant=start["tenant"]).delete()
            return
        GroupStartDashboard.objects.update_or_create(
            group=group, tenant=start["tenant"], defaults=start["to"])

    def get_description(self, obj):
        p = getattr(obj, "profile", None)
        return p.description if p else ""

    def get_built_in(self, obj):
        p = getattr(obj, "profile", None)
        return bool(p and p.built_in)

    def get_can_make_superusers(self, obj) -> bool:
        if "_strong_groups" not in self.context:  # once for a whole list
            self.context["_strong_groups"] = set(
                superuser_guard.strong_groups().values_list("pk", flat=True))
        return obj.pk in self.context["_strong_groups"]

    # The list annotates both (#444); a bare instance counts.
    def get_user_count(self, obj) -> int:
        n = getattr(obj, "user_n", None)
        return n if n is not None else obj.user_set.count()

    def get_permission_count(self, obj) -> int:
        n = getattr(obj, "permission_n", None)
        return n if n is not None else obj.object_permissions.count()

    @transaction.atomic
    def create(self, validated):
        desc = validated.pop("set_description", "")
        site_role = validated.pop("site_role", None)
        start = validated.pop("start_dashboard", None)
        group = Group.objects.create(**validated)
        GroupProfile.objects.create(group=group, description=desc or "")
        self._set_start(group, start)
        _apply_site_role(self.context.get("request"), site_role, group_ids=[group.id])
        return group

    @transaction.atomic
    def update(self, group, validated):
        desc = validated.pop("set_description", None)
        start = validated.pop("start_dashboard", None)
        for k, v in validated.items():
            setattr(group, k, v)
        group.save()
        if desc is not None:
            GroupProfile.objects.update_or_create(
                group=group, defaults={"description": desc}
            )
        self._set_start(group, start)
        return group

    class Meta:
        model = Group
        fields = ["id", "name", "description", "built_in", "user_count",
                  "permission_count", "can_make_superusers", "set_description", "site_role", "start_dashboard"]
        read_only_fields = ["id"]


class GroupViewSet(_AccessBulkMixin, EditVersionMixin, viewsets.ModelViewSet):
    """``bulk-delete`` keeps a built-in group, and the groups through which
    the caller manages users when it would take all of them
    (:func:`auth_api.bulk_guards.group_blockers`) - as the single delete."""

    queryset = Group.objects.all().select_related("profile").order_by("name")
    serializer_class = GroupSerializer
    permission_classes = [IsAuthenticated, RBACObjectPermission, DeploymentAdminForWrites]
    rbac_object_type = "group"

    def _bulk_ids(self, request):
        return int_bulk_ids(request, MAX_IDS)

    def bulk_blockers(self, rows):
        from .bulk_guards import group_blockers

        out = group_blockers(self.request.user, rows)
        for g in rows:
            if getattr(getattr(g, "profile", None), "built_in", False):
                out[g.pk] = "Built-in groups can't be deleted."
        return {**out, **super().bulk_blockers(rows)}

    def get_queryset(self):
        from django.db.models import Count

        # Distinct: the two many-to-many joins multiply each other's rows.
        return super().get_queryset().annotate(
            user_n=Count("user", distinct=True),
            permission_n=Count("object_permissions", distinct=True),
        )

    @extend_schema(
        summary="The dashboards a group's members can start on",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "`options` (`id`, `name`): the built-in dashboards and the active "
                "tenant's that the group can see. `value`: the group's choice there, "
                "or null. Without `?group=<id>`: for a group not made yet. "
                "Deployment administrators only."
            ),
        ),
        parameters=[OpenApiParameter("group", OpenApiTypes.INT, OpenApiParameter.QUERY)],
    )
    @action(detail=False, methods=["get"], url_path="start-dashboards")
    def start_dashboards(self, request):
        from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

        from api.views import _get_active_tenant
        from core.dashboards import group_start_options, group_start_value

        # Names dashboards the caller may not see on their own list.
        if not can_manage_deployment(request.user):
            raise PermissionDenied(DeploymentAdminForWrites.message)
        tenant = _get_active_tenant(request)
        if tenant is None:
            raise ValidationError({"detail": "No active tenant."})
        raw, group = request.query_params.get("group"), None
        if raw:
            group = self.get_queryset().filter(pk=raw).first() if raw.isdecimal() else None
            if group is None:
                raise NotFound()
        return Response({
            "value": group_start_value(tenant, group) if group else None,
            "options": group_start_options(tenant, group),
        })

    def destroy(self, request, *args, **kwargs):
        group = self.get_object()
        why = self.bulk_blockers([group]).get(group.pk)
        if why is not None:
            return Response({"detail": why}, status=status.HTTP_409_CONFLICT)
        return super().destroy(request, *args, **kwargs)


# ─── Object permissions ──────────────────────────────────────────────────────
def _is_builtin_admin_grant(perm) -> bool:
    """The seeded Administrator grant: its seeded name, held by the built-in
    Administrator group."""
    from .builtin_groups import grant_names

    return perm.name in grant_names("Administrator") and perm.groups.filter(
        name="Administrator", profile__built_in=True
    ).exists()


class ObjectPermissionSerializer(serializers.ModelSerializer):
    json_texts = ("object_types", "actions")
    constraints = JSONObjectsField(
        required=False, allow_null=True,
        help_text="Queryset filter limiting which rows. A dict, or a list of dicts "
                  "OR'd together. Null/empty = all rows.",
    )

    groups = serializers.SerializerMethodField()
    users = serializers.SerializerMethodField()
    tenants = serializers.SerializerMethodField()
    group_ids = serializers.PrimaryKeyRelatedField(
        source="groups", queryset=Group.objects.all(), many=True,
        write_only=True, required=False,
    )
    user_ids = serializers.PrimaryKeyRelatedField(
        source="users", queryset=User.objects.all(), many=True,
        write_only=True, required=False,
    )
    tenant_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False
    )
    sites = serializers.SerializerMethodField()
    site_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False
    )

    def get_groups(self, obj):
        return [{"id": g.id, "name": g.name} for g in obj.groups.all()]

    def get_users(self, obj):
        return [{"id": u.id, "username": u.username} for u in obj.users.all()]

    def get_tenants(self, obj):
        return [{"id": str(t.id), "name": t.name} for t in obj.tenants.all()]

    def get_sites(self, obj):
        return [{"id": str(s.id), "name": s.name} for s in obj.sites.all()]

    def validate_actions(self, value):
        bad = [a for a in value if a not in ACTIONS]
        if bad:
            raise serializers.ValidationError(f"Unknown actions: {bad}")
        return value

    def validate_object_types(self, value):
        # "*" no longer reaches users, groups and permissions. A browser tab
        # opened before the upgrade (or a script) still writes a bare ["*"],
        # which on the built-in Administrator grant would silently demote
        # every administrator.
        instance = self.instance
        if (
            instance is not None
            and "*" in (value or [])
            and not all(t in value for t in ACCESS_TYPES)
            and _is_builtin_admin_grant(instance)
        ):
            raise serializers.ValidationError(
                "The Administrator grant must keep Users, Groups and "
                "Permissions. Reload the page and save again."
            )
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        actor = getattr(self.context.get("request"), "user", None)
        if not superuser_guard.may_give(actor):
            problems = superuser_guard.permission_problems(self.instance, attrs)
            if problems:
                raise serializers.ValidationError(problems)
        # Users, groups and permissions have no site, and nothing that checks
        # them reads row constraints, so either limit on a grant naming them
        # would look narrower than it is: its holders manage every account.
        if not {"object_types", "site_ids", "constraints"} & set(attrs):
            return attrs  # an enable/rename of an existing grant
        inst = self.instance
        types = attrs.get("object_types", getattr(inst, "object_types", None)) or []
        constraints = attrs.get("constraints", getattr(inst, "constraints", None))
        if not any(t in types for t in ACCESS_TYPES):
            if {"object_types", "constraints"} & set(attrs):
                wrong = limits.problems(types, constraints)
                if wrong:
                    raise serializers.ValidationError({"constraints": wrong})
            return attrs
        if "site_ids" in attrs:
            has_sites = bool(attrs["site_ids"])
        else:
            has_sites = inst is not None and inst.sites.exists()
        if isinstance(constraints, dict):
            constrained = bool(constraints)
        elif isinstance(constraints, list):
            constrained = any(isinstance(d, dict) and d for d in constraints)
        else:
            constrained = False
        errors = {}
        if has_sites:
            errors["site_ids"] = [
                "Users, groups and permissions have no site, so a site limit "
                "does not narrow them. Remove the sites, or grant those types "
                "on their own."
            ]
        if constrained:
            errors["constraints"] = [
                "Row constraints do not narrow users, groups or permissions. "
                "Remove them, or grant those types on their own."
            ]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def validate_tenant_ids(self, value):
        from core.models import Tenant

        return self._known(Tenant, value, "tenants")

    def validate_site_ids(self, value):
        from api.models import Site

        return self._known(Site, value, "sites")

    @staticmethod
    def _known(model, ids, noun):
        # Dropping the unknown ones could leave an empty limit, which means all.
        if model.objects.filter(id__in=ids).count() != len(set(ids)):
            raise serializers.ValidationError(
                f"Some of these {noun} no longer exist. Reload the page and save again."
            )
        return ids

    def _tenants(self, instance, tenant_ids):
        from core.models import Tenant

        instance.tenants.set(Tenant.objects.filter(id__in=tenant_ids))

    def _sites(self, instance, site_ids):
        from api.models import Site

        instance.sites.set(Site.objects.filter(id__in=site_ids))

    def create(self, validated):
        tids = validated.pop("tenant_ids", None)
        sids = validated.pop("site_ids", None)
        obj = super().create(validated)
        if tids is not None:
            self._tenants(obj, tids)
        if sids is not None:
            self._sites(obj, sids)
        return obj

    def update(self, instance, validated):
        tids = validated.pop("tenant_ids", None)
        sids = validated.pop("site_ids", None)
        obj = super().update(instance, validated)
        if tids is not None:
            self._tenants(obj, tids)
        if sids is not None:
            self._sites(obj, sids)
        return obj

    class Meta:
        model = ObjectPermission
        fields = ["id", "name", "description", "enabled", "object_types",
                  "actions", "constraints", "tenants", "sites", "groups", "users",
                  "group_ids", "user_ids", "tenant_ids", "site_ids",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ObjectPermissionViewSet(_AccessBulkMixin, BulkEditMixin, EditVersionMixin, viewsets.ModelViewSet):
    """``bulk-update`` enables, disables and describes grants; what a grant
    reaches and who holds it stay one grant at a time. ``bulk-delete`` and
    disabling keep the built-in Administrator grant, and the grants through
    which the caller manages users when it would take all of them
    (:func:`auth_api.bulk_guards.permission_blockers`) - as a single delete
    or edit does."""

    queryset = (
        ObjectPermission.objects.all()
        .prefetch_related("groups", "users", "tenants", "sites")
        .order_by("name")
    )
    serializer_class = ObjectPermissionSerializer
    permission_classes = [IsAuthenticated, RBACObjectPermission, DeploymentAdminForWrites]
    rbac_object_type = "objectpermission"
    bulk_edit = BulkEditSpec(fields=("enabled", "description"), tags=False)

    def bulk_blockers(self, rows):
        from .bulk_guards import permission_blockers

        return {**permission_blockers(self.request.user, rows), **super().bulk_blockers(rows)}

    def check_bulk_rows(self, rows, updates):
        from rest_framework.exceptions import ValidationError

        from .bulk_guards import permission_blockers

        if updates.get("enabled") is not False:
            if updates.get("enabled") and not superuser_guard.may_give(self.request.user):
                for p in rows:
                    if not p.enabled and superuser_guard.carries(p.object_types, p.actions):
                        raise ValidationError(
                            {"enabled": f"{p.name}: {superuser_guard.WIDER_REFUSED}"})
            return
        for pk, why in permission_blockers(self.request.user, rows).items():
            name = next(p.name for p in rows if p.pk == pk)
            raise ValidationError({"enabled": f"{name}: {why}"})

    def perform_update(self, serializer):
        from rest_framework.exceptions import ValidationError

        from .bulk_guards import permission_blockers

        perm = serializer.instance
        if serializer.validated_data.get("enabled") is False and perm.enabled:
            why = permission_blockers(self.request.user, [perm]).get(perm.pk)
            if why is not None:
                raise ValidationError({"enabled": why})
        super().perform_update(serializer)

    def destroy(self, request, *args, **kwargs):
        perm = self.get_object()
        why = self.bulk_blockers([perm]).get(perm.pk)
        if why is not None:
            return Response({"detail": why}, status=status.HTTP_409_CONFLICT)
        return super().destroy(request, *args, **kwargs)

    def get_queryset(self):
        # Scope to permissions that APPLY to the active tenant - an empty
        # ``tenants`` set means "all tenants" (global), otherwise the active
        # tenant must be in it. Without this the list exposed every tenant's
        # ObjectPermission rows (their names/constraints/site scoping).
        from django.db.models import Q

        from api.views import _get_active_tenant

        qs = super().get_queryset()
        if getattr(self.request.user, "is_superuser", False):
            return qs
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return qs.none()
        return qs.filter(Q(tenants=tenant) | Q(tenants__isnull=True)).distinct()


# ─── Registry (for the permission form pickers) ──────────────────────────────
@extend_schema(
    summary="RBAC registry for the permission form pickers: object types and "
    "available actions",
    tags=["rbac"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="{object_types: [...], actions: [...], wildcard_excluded: "
        "[...]} used to populate the permission-builder pickers. "
        "wildcard_excluded lists the types \"*\" does not reach; a grant "
        "reaches them only by naming them. named_only lists the actions "
        "\"*\" never carries. not_announced lists the types webhooks, automation "
        "targets and pipelines never hear of.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def rbac_object_types(request):
    return Response({
        "object_types": registry_payload(),
        "actions": ACTIONS,
        "wildcard_excluded": [*ACCESS_TYPES, *PERSONAL_TYPES],
        "named_only": sorted(NAMED_ONLY_VERBS),
        "not_announced": list(PERSONAL_TYPES),
    })


def _apply_site_role(request, site_role, *, user_ids=None, group_ids=None):
    """Attach a one-click site role during user/group creation. No-op when
    ``site_role`` is absent. Requires an active tenant + admin; raises
    ValidationError on a bad shape so the whole create rolls back cleanly.
    (User/group creation is already deployment-admin gated by the viewset.)
    """
    if not site_role:
        return
    from rest_framework.exceptions import PermissionDenied, ValidationError

    from api.models import Site
    from api.views import _get_active_tenant

    from .permissions import can_manage_admin

    role = (site_role or {}).get("role")
    if role not in ("editor", "viewer"):
        raise ValidationError({"site_role": "role must be 'editor' or 'viewer'."})
    tenant = _get_active_tenant(request) if request is not None else None
    if tenant is None:
        raise ValidationError({"site_role": "No active tenant to scope the role to."})
    user = getattr(request, "user", None)
    if not (user and (user.is_superuser or can_manage_admin(user, tenant))):
        raise PermissionDenied("Admin required to assign a site role.")
    sites = list(Site.objects.filter(
        id__in=uuids_of(site_role, "site_ids"), tenant=tenant
    ))
    if not sites:
        raise ValidationError({"site_role": "Pick at least one site in this tenant."})
    assemble_site_role(
        tenant, role, sites,
        user_ids=user_ids, group_ids=group_ids,
        silo=bool(site_role.get("silo")), name=site_role.get("name"),
    )
    # Land the user on the tenant their grants live in - a user with several
    # tenants otherwise starts on the FIRST allowed one, which may be an empty
    # tenant where these grants don't apply (looks like "I can see nothing").
    if user_ids:
        UserProfile.objects.filter(
            user_id__in=user_ids, current_tenant__isnull=True
        ).update(current_tenant=tenant)


def assemble_site_role(tenant, role, sites, *, user_ids=None, group_ids=None,
                       silo=False, name=None):
    """Build the ObjectPermission combo for a site role and attach it to the
    given users/groups. The single source of truth for what a "site editor" or
    "site viewer" gets - reused by the one-click endpoint AND by user/group
    creation, so the grants never drift.

    * ``editor`` - site-scoped write on every site-bound type, plus (unless
      ``silo``) an unscoped ``view`` grant so local IT can read the whole
      tenant. Catalog types (tags, device types, zones, …) join the write
      grant when the tenant runs enhanced site separation, so a site editor can
      manage their site-LOCAL catalog entries.
    * ``viewer`` - site-scoped ``view`` only.

    Both roles can open the sites they cover (#415): the viewer's grant names
    ``site`` too, and a silo editor gets a site-scoped view grant on ``site``
    of its own (``- site record``) - never change or delete, which stay
    with administrators.

    Both also read the catalogs their types reference (#425,
    ``site_role_catalog_types``): the viewer's grant names them, and a silo
    editor gets ``- catalog view``. View only, limited to the same sites.

    Returns the created ObjectPermission rows. Callers own authorisation.
    """
    from core.effective_settings import separation_enabled

    from .site_paths import (
        CATALOG_SITE_PATHS,
        SITE_ROLE_SITE_FENCED,
        site_role_catalog_types,
        site_role_types,
    )

    sites = list(sites)
    user_ids = list(user_ids or [])
    group_ids = list(group_ids or [])
    label = (name or ", ".join(s.name for s in sites)).strip() or "Site role"

    # Site-bound object types the role manages *at* the site: not the Site
    # record, the sitesettings admin surface or the integration records
    # (SITE_ROLE_EXCLUDED). Add the local/global catalog types only when
    # separation is on (else they ignore site scope and a scoped grant would
    # silently apply tenant-wide).
    types = site_role_types()
    if separation_enabled(tenant):
        types = sorted(set(types) | set(CATALOG_SITE_PATHS))
    # Planned changes at the role's sites (planning.access keeps them there).
    types = sorted(set(types) | set(SITE_ROLE_SITE_FENCED))

    # The catalogs those types point at (device types, roles, statuses, tags,
    # custom fields, …), view only, so the pickers and an import by name work
    # without the read-all grant (#425). Limited to the same sites: a catalog
    # with locality then shows global entries and these sites' local ones
    # while separation is on, and ignores the limit (tenant-wide) otherwise.
    catalogs = site_role_catalog_types()

    created = []

    def make(nm, object_types, actions, scoped):
        p = ObjectPermission.objects.create(
            name=nm[:128], object_types=object_types, actions=actions,
        )
        p.tenants.set([tenant])
        if scoped:
            p.sites.set(sites)
        if user_ids:
            p.users.set(User.objects.filter(id__in=user_ids))
        if group_ids:
            p.groups.set(Group.objects.filter(id__in=group_ids))
        created.append(p)

    if role == "editor":
        make(f"{label} - site edit", types,
             ["view", "add", "change", "delete"], scoped=True)
        if silo:
            make(f"{label} - site record", ["site"], ["view"], scoped=True)
            make(f"{label} - catalog view", catalogs, ["view"], scoped=True)
        else:
            make(f"{label} - read all", ["*"], ["view"], scoped=False)
    else:  # viewer
        make(f"{label} - site view", sorted({*types, *catalogs, "site"}), ["view"],
             scoped=True)
    return created


@extend_schema(
    summary="One-click site role - assemble the ObjectPermission combo for a "
    "site editor or viewer and attach it to users/groups",
    tags=["rbac"],
    request=inline_serializer(
        name="CreateSiteRoleRequest",
        fields={
            "role": serializers.ChoiceField(choices=["editor", "viewer"]),
            "site_ids": serializers.ListField(child=serializers.UUIDField()),
            "name": serializers.CharField(required=False, allow_blank=True),
            "user_ids": serializers.ListField(
                child=serializers.IntegerField(), required=False
            ),
            "group_ids": serializers.ListField(
                child=serializers.IntegerField(), required=False
            ),
            "silo": serializers.BooleanField(required=False),
        },
    ),
    responses={
        201: inline_serializer(
            name="CreateSiteRoleResponse",
            fields={
                "created": ObjectPermissionSerializer(many=True),
            },
        )
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_site_role(request):
    """One-click site role - assembles the ObjectPermission combo for:

    * ``editor`` - edit *own site* (site-bound types scoped to the sites) **plus**
      read everything (an unscoped view grant). The "local IT" recipe.
    * ``viewer`` - read *own site* only (site-bound types scoped, nothing broader).

    Body: ``{role, site_ids[], name?, user_ids?[], group_ids?[]}``.

    Gated to permission admins - **except** when the deployment enables
    ``allow_site_editor_delegation``: then a local site *editor* may also create
    a **viewer** role, but only for sites they themselves edit. They can never
    mint editors or reach a site outside their own scope.
    """
    from api.models import Site
    from api.views import _get_active_tenant
    from .permissions import can_manage_admin
    from .rbac import editable_sites

    user = request.user
    tenant = _get_active_tenant(request)

    data = request.data or {}
    role = data.get("role")
    if role not in ("editor", "viewer"):
        return Response(
            {"detail": "role must be 'editor' or 'viewer'."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    sites = list(
        Site.objects.filter(id__in=uuids_of(data, "site_ids"), tenant=tenant)
    ) if tenant else []
    if not sites:
        return Response(
            {"detail": "Pick at least one site in the active tenant."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Authorisation. Permission admins may create any role for any site. A
    # delegated site editor may create *viewers* for sites they edit, only when
    # the deployment allows it.
    is_admin = user.is_superuser or can_manage_admin(user, tenant)
    if not is_admin:
        from core.effective_settings import effective_sharing

        if not effective_sharing(tenant).allow_site_editor_delegation:
            return Response(
                {"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN
            )
        if role != "viewer":
            return Response(
                {"detail": "Site editors may only invite viewers."},
                status=status.HTTP_403_FORBIDDEN,
            )
        own = editable_sites(user, tenant)  # None = any site, set() = none
        if own is not None:
            outside = {s.id for s in sites} - own
            if not own or outside:
                return Response(
                    {"detail": "You may only invite viewers to sites you edit."},
                    status=status.HTTP_403_FORBIDDEN,
                )
    user_ids = ints_of(data, "user_ids")
    group_ids = ints_of(data, "group_ids")
    # A delegated (non-admin) site editor may only grant to members of the
    # active tenant, and not to global groups - otherwise they could attach a
    # permission to a user in another tenant (issue #59 delegation leak).
    if not is_admin:
        member_ids = set(
            UserProfile.objects.filter(
                tenants=tenant, user_id__in=user_ids
            ).values_list("user_id", flat=True)
        )
        user_ids = [uid for uid in user_ids if uid in member_ids]
        group_ids = []

    created = assemble_site_role(
        tenant, role, sites,
        user_ids=user_ids, group_ids=group_ids,
        silo=bool(data.get("silo")), name=data.get("name"),
    )
    return Response(
        {"created": [ObjectPermissionSerializer(p).data for p in created]},
        status=status.HTTP_201_CREATED,
    )


@extend_schema(
    summary="Plain-language summary of what a user can do in the active tenant "
    "(admin-only)",
    tags=["rbac"],
    request=None,
    responses=OpenApiResponse(
        response=inline_serializer(
            name="UserAccessSummary",
            fields={
                "is_admin": serializers.BooleanField(),
                "edit_scope": serializers.ChoiceField(choices=["all", "sites", "none"]),
                "read_scope": serializers.ChoiceField(choices=["all", "sites", "none"]),
                "editable_sites": inline_serializer(
                    name="UserAccessSummarySite",
                    many=True,
                    fields={
                        "id": serializers.CharField(),
                        "name": serializers.CharField(),
                    },
                ),
            },
        ),
        description="Decoded access scopes for the target user in the active tenant.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def user_access_summary(request, user_id):
    """A plain-language read of what a user can do in the active tenant, so an
    admin doesn't have to decode ObjectPermission rows. Admin-only.

    ``{is_admin, edit_scope, read_scope, editable_sites:[{id,name}]}`` where
    ``*_scope`` is ``"all"`` | ``"sites"`` | ``"none"``.
    """
    from api.views import _get_active_tenant
    from .permissions import can_manage_admin

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)
    if not (request.user.is_superuser or can_manage_admin(request.user, tenant)):
        return Response({"detail": "Admin required."}, status=403)
    target = User.objects.filter(pk=user_id).first()
    if target is None:
        return Response({"detail": "Not found."}, status=404)

    return Response(access_summary(target, tenant))


def access_summary(target, tenant) -> dict:
    """What :func:`user_access_summary` answers about ``target``."""
    from api.models import Site

    from .permissions import can_manage_admin
    from .rbac import editable_sites, site_scope

    if target.is_superuser or can_manage_admin(target, tenant):
        return {
            "is_admin": True, "edit_scope": "all", "read_scope": "all",
            "editable_sites": [],
        }
    edit = editable_sites(target, tenant)   # None=all, set()=none, {ids}
    # Read scope: any unscoped view grant on a site type → sees all.
    read_all = site_scope(target, tenant, "prefix", "view") is None
    site_ids = [] if edit in (None, set()) else sorted(edit, key=str)
    sites = Site.objects.filter(tenant=tenant, id__in=site_ids)
    return {
        "is_admin": False,
        "edit_scope": "all" if edit is None else ("sites" if edit else "none"),
        "read_scope": "all" if read_all else ("sites" if edit else "none"),
        "editable_sites": [{"id": str(s.id), "name": s.name} for s in sites],
    }
