"""ServiceNow connections: CRUD, connection test and column listing. The
import around them is in :mod:`integrations.servicenow_import_api`.

Nothing here writes to ServiceNow.
"""
from __future__ import annotations

from django.db.models import Count, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from api.viewsets import TenantScopedViewSet
from auth_api import rbac

from . import servicenow_runs as runs_
from .connections_api import AddressPlacementSerializerMixin
from .models import ServiceNowChange, ServiceNowConnection, ServiceNowRun
from .servicenow_client import (
    COLUMN_TABLE_PREFIXES,
    ServiceNowClient,
    ServiceNowError,
    list_columns,
    normalize_instance,
    test_connection,
    valid_table,
)
from .servicenow_import_api import ServiceNowImportActions, _visible_devices
from .servicenow_setup import DEFAULT_USER, build_scripts
from .toggles import IntegrationToggleMixin

#: auth kind → (identity field, secret field); also the stored keys.
CREDENTIAL_FIELDS = {
    "oauth": ("client_id", "client_secret"),
    "basic": ("username", "password"),
}


def _secret_field():
    return serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )


class ServiceNowConnectionSerializer(
    AddressPlacementSerializerMixin, serializers.ModelSerializer
):
    client_id = serializers.CharField(write_only=True, required=False, allow_blank=True)
    client_secret = _secret_field()
    username = serializers.CharField(write_only=True, required=False, allow_blank=True)
    password = _secret_field()
    credentials_set = serializers.SerializerMethodField()
    last_run = serializers.SerializerMethodField()
    #: Open review rows the reader may see; null when not counted.
    open_review = serializers.SerializerMethodField()
    auth_kind_display = serializers.CharField(source="get_auth_kind_display", read_only=True)
    # Longer than the column: a pasted URL is cut down to its host.
    instance = serializers.CharField(max_length=2000)

    poll_interval_minutes = serializers.IntegerField(
        min_value=5, max_value=10_080, required=False)
    grace_days = serializers.IntegerField(min_value=0, max_value=365, required=False)

    def get_last_run(self, obj) -> dict | None:
        """The newest run: ``id``, ``started_at``, ``finished_at``, ``state``
        and ``counts``."""
        newest = getattr(obj, "newest_runs", None)
        if newest is None:
            newest = obj.runs.order_by("-started_at")[:1]
        run = next(iter(newest), None)
        return None if run is None else runs_.summary(run)

    def get_credentials_set(self, obj) -> bool:
        secret = CREDENTIAL_FIELDS[obj.auth_kind][1]
        return bool((obj.credentials or {}).get(secret))

    def get_open_review(self, obj) -> int | None:
        return getattr(obj, "open_review", None)

    def validate_instance(self, value):
        try:
            return normalize_instance(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from None

    def validate(self, attrs):
        given = {
            key: attrs.pop(key, "") for pair in CREDENTIAL_FIELDS.values() for key in pair
        }
        current = self.instance
        kind = attrs.get("auth_kind") or (current.auth_kind if current else "oauth")
        identity, secret = CREDENTIAL_FIELDS[kind]
        stored = {}
        if current is not None and current.auth_kind == kind:
            stored = current.credentials or {}
        moved = current is not None and attrs.get("instance", current.instance) != current.instance
        if moved and not given[secret]:
            # Otherwise a stored secret could be sent to a host of the
            # editor's choosing.
            raise serializers.ValidationError(
                {secret: "Enter it again: the instance address changed."}
            )
        creds = {
            identity: given[identity] or stored.get(identity, ""),
            secret: given[secret] or stored.get(secret, ""),
        }
        # An edit that leaves the login alone does not have to repeat it.
        if not stored or given[identity] or given[secret]:
            missing = {k: "This field is required." for k, v in creds.items() if not v}
            if missing:
                raise serializers.ValidationError(missing)
            if creds != stored:
                attrs["credentials"] = creds
        if current is not None and (
            moved or "credentials" in attrs
            or attrs.get("verify_ssl", current.verify_ssl) != current.verify_ssl
        ):
            # The last result describes a connection that no longer exists.
            attrs.update(last_test_at=None, last_test_status="", last_test_error="",
                         last_test_tables=[])
        if moved:
            # Another instance: the next run is a first one again.
            attrs.update(last_full_at=None, synced_through=None, unmatched_models=[])
        return attrs

    class Meta:
        model = ServiceNowConnection
        fields = ["id", "name", "instance", "auth_kind", "auth_kind_display",
                  "client_id", "client_secret", "username", "password",
                  "credentials_set", "open_review", "verify_ssl", "sync_mode", "enabled",
                  *AddressPlacementSerializerMixin.PLACEMENT_FIELDS,
                  "poll_interval_minutes", "grace_days", "setup_at", "import_tables",
                  "import_assets", "last_sync_at", "last_sync_status", "last_sync_error",
                  "last_sync_counts", "last_full_at", "queued_at", "last_run",
                  "last_test_at", "last_test_status", "last_test_error",
                  "last_test_tables", "created_at", "updated_at"]
        read_only_fields = ["id", "last_test_at", "last_test_status", "last_test_error",
                            "last_test_tables", "setup_at", "import_tables",
                            "import_assets", "last_sync_at", "last_sync_status", "last_sync_error",
                            "last_sync_counts", "last_full_at", "queued_at",
                            *AddressPlacementSerializerMixin.PLACEMENT_READ_ONLY,
                            "created_at", "updated_at"]


class AddOrChangeConnection(BasePermission):
    """May add or change connections. A grant limited to some sites may not."""

    def has_permission(self, request, view):
        from api.views import _get_active_tenant

        tenant = _get_active_tenant(request)
        return any(
            rbac.has_unscoped_action(request.user, tenant, "servicenowconnection", action)
            for action in ("add", "change")
        )


class ServiceNowConnectionViewSet(
    ServiceNowImportActions, IntegrationToggleMixin, TenantScopedViewSet
):
    integration_keys = ("servicenow",)
    queryset = ServiceNowConnection.objects.select_related("tenant", "vrf").order_by("name")
    serializer_class = ServiceNowConnectionSerializer
    # Columns carry live values out of ServiceNow, read with the stored login:
    # more than seeing that a connection exists.
    rbac_action_map = {"columns": "change", "setup": "change", "locations": "change",
                       "fields": "change", "asset_categories": "change"}

    def get_permissions(self):
        if self.action == "setup_script":
            return [IsAuthenticated(), AddOrChangeConnection()]
        return super().get_permissions()

    @action(detail=False, methods=["get"], url_path="setup-script")
    def setup_script(self, request):
        """The scripts that set up, and undo, ``?user=`` in ServiceNow.

        Only text: nothing is stored and ServiceNow is not contacted."""
        user = request.query_params.get("user", DEFAULT_USER)
        try:
            return Response({"user": user, **build_scripts(user)})
        except ValueError as exc:
            raise serializers.ValidationError({"user": str(exc)}) from None

    def get_queryset(self):
        qs = super().get_queryset()
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(name__icontains=search) | qs.filter(instance__icontains=search)
        if self.action in ("list", "retrieve"):
            qs = self._with_open_review(qs).prefetch_related(Prefetch(
                "runs", to_attr="newest_runs",
                queryset=ServiceNowRun.objects.order_by("-started_at").defer(
                    "made", "unmatched")[:1]))
        return qs

    def _with_open_review(self, qs):
        """``open_review``: the rows the Review tab would show this reader,
        one subquery for the whole page. Left out without the right to see them."""
        from api.views import _get_active_tenant

        request = self.request
        tenant = _get_active_tenant(request)
        if tenant is None or not rbac.has_action(
                request.user, tenant, "servicenowchange", "view"):
            return qs
        rows = rbac.restrict_queryset(
            ServiceNowChange.objects.filter(tenant=tenant, ignored=False),
            request.user, tenant, "servicenowchange", "view")
        if not request.user.is_superuser:
            rows = rows.filter(Q(device=None) | Q(
                device__in=_visible_devices(request, tenant).values("pk")))
        count = rows.filter(connection=OuterRef("pk")).order_by().values(
            "connection").annotate(n=Count("pk")).values("n")
        return qs.annotate(open_review=Coalesce(Subquery(count), 0))

    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Sign in and report, per table, whether it can be read.

        Always 200: a failed test is an answer, in ``status`` and ``error``."""
        conn = self.get_object()
        result = test_connection(conn)
        # A queryset update: a test is not an edit, so it stays out of the
        # change log. Skipped when the connection was edited meanwhile.
        ServiceNowConnection.objects.filter(pk=conn.pk, updated_at=conn.updated_at).update(
            last_test_at=timezone.now(), last_test_status=result["status"],
            last_test_error=result["error"], last_test_tables=result["tables"],
        )
        return Response({"ok": result["status"] != "failed", **result})

    @action(detail=True, methods=["get"])
    def columns(self, request, pk=None):
        """The columns of ``?table=``, with types and sample values."""
        conn = self.get_object()
        table = request.query_params.get("table", "").strip()
        if not valid_table(table) or not table.startswith(COLUMN_TABLE_PREFIXES):
            raise serializers.ValidationError(
                {"table": "Give an inventory table, e.g. cmdb_ci_netgear."}
            )
        try:
            with ServiceNowClient(conn) as client:
                return Response(list_columns(client, table))
        except ServiceNowError as exc:
            return Response(
                {"detail": str(exc), "code": exc.code, "retry_after": exc.retry_after},
                status=502,
            )
