"""API-token self-service - a user manages their own tokens. The full key is
returned exactly once, at creation. Only a signed-in session may manage tokens:
a token can't mint, list or revoke tokens."""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from . import write_modes
from .models import ApiToken, generate_api_key, hash_api_key
from .prove import require_proof, token_reads_secrets

User = get_user_model()


def active_token_count(user) -> int:
    """The user's own tokens that still work: run tokens and expired ones
    don't count against ``API_MAX_TOKENS_PER_USER`` (#457)."""
    return (
        ApiToken.objects.filter(user=user, kind="user")
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))
        .count()
    )


def may_reveal_something(user, tenant) -> bool:
    from .rbac import effective_actions

    if user.is_superuser:
        return True
    actions = effective_actions(user, tenant)
    # A certificate request's key comes with changing the request.
    return any("reveal" in given for given in actions.values()) \
        or "change" in actions.get("certificaterequest", ())


class SessionOnly(BasePermission):
    """Refuse a request that authenticated with an API token (#318).

    Nothing legitimately manages tokens with a token: the SPA creates and
    revokes them from the session, and scripts, agents and runners only use
    the one they were given. Letting a token through would let a short-lived,
    read-only or run token mint a permanent full-scope one for any tenant its
    owner can reach, so the check applies to every action on the viewset.
    """

    message = "API tokens are managed from a signed-in session, not with a token."

    def has_permission(self, request, view):
        return not isinstance(getattr(request, "auth", None), ApiToken)


class ApiTokenSerializer(serializers.ModelSerializer):
    tenant = serializers.SerializerMethodField()
    is_expired = serializers.BooleanField(read_only=True)
    tenant_id = serializers.UUIDField(write_only=True)
    #: What it may do now: ``scope``, or less when the tenant allows less.
    mode = serializers.CharField(read_only=True)
    #: May it read stored secrets now: allowed to, and nothing else forbids it.
    secrets_now = serializers.SerializerMethodField()

    def get_secrets_now(self, obj) -> bool:
        return token_reads_secrets(obj)

    def get_tenant(self, obj):
        return {"id": str(obj.tenant_id), "name": obj.tenant.name}

    class Meta:
        model = ApiToken
        fields = ["id", "name", "tenant", "tenant_id", "prefix", "scope", "mode", "kind",
                  "reads_secrets", "secrets_now", "last_used_at", "expires_at", "is_expired", "created_at"]
        read_only_fields = ["id", "prefix", "mode", "kind", "last_used_at", "is_expired",
                            "created_at"]


class ApiTokenViewSet(viewsets.ModelViewSet):
    serializer_class = ApiTokenSerializer
    permission_classes = [IsAuthenticated, SessionOnly]
    http_method_names = ["get", "post", "delete"]

    def get_queryset(self):
        return (
            ApiToken.objects.filter(user=self.request.user, kind="user")
            .select_related("tenant")
            .order_by("-created_at")
        )

    def create(self, request, *args, **kwargs):
        from auth_api.permissions import user_tenants

        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        tenant_id = ser.validated_data["tenant_id"]
        tenant = user_tenants(request.user).filter(pk=tenant_id).first()
        if tenant is None:
            return Response(
                {"tenant_id": "You don't have access to that tenant."},
                status=400,
            )
        scope = ser.validated_data.get("scope", write_modes.FULL)
        most = write_modes.cap(tenant.pk, "token")
        if write_modes.lowest(scope, most) != scope:
            return Response({"scope": ["API tokens in this tenant may only "
                                       + ("propose changes." if most == write_modes.PROPOSE
                                          else "read.")]}, status=400)
        reads_secrets = ser.validated_data.get("reads_secrets", False)
        if reads_secrets:
            self._may_allow_secrets(request, tenant, scope)
        key = generate_api_key()
        with transaction.atomic():
            # Lock the user row so parallel creates can't each see room left.
            User.objects.select_for_update().filter(pk=request.user.pk).first()
            limit = settings.API_MAX_TOKENS_PER_USER
            if active_token_count(request.user) >= limit:
                return Response(
                    {"detail": f"You already have {limit} active API tokens, the most "
                               "allowed. Revoke one you no longer use first."},
                    status=400,
                )
            token = ApiToken.objects.create(
                user=request.user,
                tenant=tenant,
                name=ser.validated_data["name"],
                key_hash=hash_api_key(key),
                prefix=key[:11],
                expires_at=ser.validated_data.get("expires_at"),
                scope=scope,
                reads_secrets=reads_secrets,
            )
        data = ApiTokenSerializer(token).data
        data["key"] = key  # shown once, never again
        return Response(data, status=201)

    @staticmethod
    def _may_allow_secrets(request, tenant, scope) -> None:
        """Whoever hands out reading secrets may read them, and just proved
        it's them."""
        from core.models import DeploymentSettings

        if not DeploymentSettings.load().tokens_may_read_secrets:
            raise PermissionDenied("API tokens may not read stored secrets on this install.")
        if scope != write_modes.FULL:
            raise ValidationError({"reads_secrets": ["Only for a token that writes live."]})
        if not may_reveal_something(request.user, tenant):
            raise PermissionDenied("You may not reveal secrets in this tenant yourself.")
        require_proof(request, "let a token read stored secrets")

    @extend_schema(request=OpenApiTypes.OBJECT, responses=ApiTokenSerializer)
    @action(detail=True, methods=["post"], url_path="stored-secrets")
    def stored_secrets(self, request, pk=None):
        """``{"allow": true}``: let the token read the stored secrets you may
        reveal. ``false`` takes it back, which needs no proof."""
        token = self.get_object()
        allow = request.data.get("allow") if isinstance(request.data, dict) else None
        if not isinstance(allow, bool):
            raise ValidationError({"allow": ["true or false."]})
        if allow and not token.reads_secrets:
            self._may_allow_secrets(request, token.tenant, token.scope)
        token.reads_secrets = allow
        token.save(update_fields=["reads_secrets", "updated_at"])
        return Response(ApiTokenSerializer(token).data)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"], url_path="secret-tenants")
    def secret_tenants(self, request):
        """The ids of your tenants where you may let a token read secrets."""
        from auth_api.permissions import user_tenants
        from core.models import DeploymentSettings

        if not DeploymentSettings.load().tokens_may_read_secrets:
            return Response({"tenants": []})
        return Response({"tenants": [str(t.pk) for t in user_tenants(request.user)
                                     if may_reveal_something(request.user, t)]})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def modes(self, request):
        """``{tenant id: the most a token may do there}`` for your tenants."""
        from auth_api.permissions import user_tenants

        return Response({str(t.pk): write_modes.cap(t.pk, "token")
                         for t in user_tenants(request.user)})
