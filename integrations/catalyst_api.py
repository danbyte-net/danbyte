"""Cisco Catalyst Center: connections, setup, preview, the review list and
the linked devices. Nothing here writes to the controller.
"""
from __future__ import annotations

import json
import time
import uuid
from collections import Counter

from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied
from rest_framework.response import Response

from api.io_views import KEY_REUSED
from api.models import Device, DeviceRole, DeviceType, ModuleType, Site, Status
from api.module_fit import ModuleCatalog
from api.serializers import TenantScopedPrimaryKeyRelatedField
from api.status_registry import status_offered
from api.viewsets import TenantScopedViewSet
from auth_api import rbac
from jobs.runs import KeyReused, QueueDown

from . import catalyst_apply as apply_
from . import catalyst_runs as runs_
from . import catalyst_sync as sync_
from .catalyst_client import (
    CatalystClient,
    CatalystError,
    normalize_address,
    test_connection,
)
from .catalyst_diagnostics import CallLog, report
from .catalyst_fields import FIELDS, GROUPS, SiteTree, clean
from .catalyst_modules import Modules, models_of
from .catalyst_plan import Config, Place, Planner
from .connections_api import AddressPlacementSerializerMixin
from .models import (
    CatalystChange,
    CatalystConnection,
    CatalystFieldMap,
    CatalystLink,
    CatalystParts,
    CatalystRun,
    CatalystSiteMap,
)
from .servicenow_fields import TypeIndex
from .toggles import IntegrationToggleMixin

MAX_PLACES = 5000
#: Below gunicorn's default 60 s: the preview runs inside a request.
PREVIEW_BUDGET = 40
PREVIEW_ROWS = 2000
#: One accept takes tens of milliseconds, a stack of full switches more.
MAX_BULK = 50
#: Rows the modules are asked about at once.
MAX_ASKED = 10_000
#: Seconds after which a batch hands back what it did not get to.
BULK_SECONDS = 25


def _uuid(value, name):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise serializers.ValidationError({name: "Not a valid id."}) from None


def _visible_devices(request, tenant):
    return rbac.restrict_queryset(
        Device.objects.filter(tenant=tenant), request.user, tenant, "device", "view")


def visible_module_types(request):
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    return rbac.restrict_queryset(
        ModuleType.objects.filter(tenant=tenant), request.user, tenant, "moduletype", "view")


def visible_changes(request, tenant):
    """The review rows the reader may see. A row shows the device's values, so
    it takes seeing the device."""
    rows = rbac.restrict_queryset(
        CatalystChange.objects.filter(tenant=tenant), request.user, tenant,
        "catalystchange", "view")
    if not request.user.is_superuser:
        rows = rows.filter(Q(device=None) | Q(
            device__in=_visible_devices(request, tenant).values("pk")))
    return rows


def _remote_error(exc: CatalystError) -> Response:
    return Response(
        {"detail": str(exc), "code": exc.code, "retry_after": exc.retry_after}, status=502)


# ─── Connections ─────────────────────────────────────────────────────────────


class CatalystConnectionSerializer(AddressPlacementSerializerMixin, serializers.ModelSerializer):
    username = serializers.CharField(write_only=True, required=False, allow_blank=True)
    password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False)
    credentials_set = serializers.SerializerMethodField()
    #: Open review rows the reader may see; null when not counted.
    open_review = serializers.SerializerMethodField()
    # Longer than the column: a pasted URL is cut down to its host.
    address = serializers.CharField(max_length=2000)
    poll_interval_minutes = serializers.IntegerField(
        min_value=15, max_value=10_080, required=False)
    grace_days = serializers.IntegerField(min_value=0, max_value=365, required=False)
    #: A run stopped part way and goes on by itself.
    unfinished = serializers.SerializerMethodField()

    def get_credentials_set(self, obj) -> bool:
        return bool((obj.credentials or {}).get("password"))

    def get_open_review(self, obj) -> int | None:
        return getattr(obj, "open_review", None)

    def get_unfinished(self, obj) -> bool:
        return bool(obj.progress)

    def validate_address(self, value):
        try:
            return normalize_address(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from None

    def validate(self, attrs):
        given = {k: attrs.pop(k, "") for k in ("username", "password")}
        current = self.instance
        stored = (current.credentials or {}) if current is not None else {}
        moved = current is not None and attrs.get("address", current.address) != current.address
        if moved and not given["password"]:
            # Otherwise a stored password could be sent to a host of the
            # editor's choosing.
            raise serializers.ValidationError(
                {"password": "Enter it again: the address changed."})
        creds = {k: given[k] or stored.get(k, "") for k in given}
        # An edit that leaves the login alone does not have to repeat it.
        if not stored or given["username"] or given["password"]:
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
                         last_test_checks=[], version="", retry_at=None)
        if moved:
            # Another controller: the next run is a first one again.
            attrs.update(last_full_at=None, unmatched_models=[], progress={}, diagnostics={})
            CatalystParts.objects.filter(connection=current).delete()
        return attrs

    class Meta:
        model = CatalystConnection
        fields = ["id", "name", "address", "username", "password", "credentials_set",
                  "verify_ssl", "sync_mode", "enabled", "open_review", "version",
                  *AddressPlacementSerializerMixin.PLACEMENT_FIELDS,
                  "poll_interval_minutes", "grace_days", "setup_at", "groups",
                  "read_interfaces", "read_modules", "last_sync_at", "last_sync_status", "last_sync_error",
                  "last_sync_counts", "last_full_at", "queued_at", "retry_at", "unfinished",
                  "last_test_at", "last_test_status", "last_test_error", "last_test_checks",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "version", "setup_at", "groups", "read_interfaces",
                            "read_modules",
                            "last_sync_at", "last_sync_status", "last_sync_error",
                            "last_sync_counts", "last_full_at", "queued_at", "retry_at",
                            "last_test_at", "last_test_status", "last_test_error",
                            "last_test_checks",
                            *AddressPlacementSerializerMixin.PLACEMENT_READ_ONLY,
                            "created_at", "updated_at"]


# ─── Setup ───────────────────────────────────────────────────────────────────


class _GroupSerializer(serializers.Serializer):
    key = serializers.ChoiceField(choices=GROUPS)
    role = TenantScopedPrimaryKeyRelatedField(
        queryset=DeviceRole.objects.all(), required=False, allow_null=True)


class _PlaceSerializer(serializers.Serializer):
    id = serializers.RegexField(r"^[0-9A-Za-z_-]{1,64}$")
    name = serializers.CharField(max_length=255)
    site = TenantScopedPrimaryKeyRelatedField(
        queryset=Site.objects.all(), required=False, allow_null=True)
    create = serializers.BooleanField(required=False, default=False)

    def validate_name(self, value):
        value = clean(value)
        if not value:
            raise serializers.ValidationError("This field may not be blank.")
        return value

    def validate(self, attrs):
        if attrs.get("site"):
            attrs["create"] = False
        elif not attrs.get("create"):
            raise serializers.ValidationError("Pick a site, or tick it to create one.")
        return attrs


class CatalystSetupSerializer(serializers.Serializer):
    groups = _GroupSerializer(many=True, allow_empty=False, max_length=len(GROUPS))
    places = _PlaceSerializer(many=True, required=False, max_length=MAX_PLACES)
    rules = serializers.DictField(
        child=serializers.ChoiceField(choices=CatalystFieldMap.RULE_CHOICES), required=False)
    read_interfaces = serializers.BooleanField(required=False, default=True)
    #: Left out: as it is.
    read_modules = serializers.BooleanField(required=False, default=None, allow_null=True)

    def validate_groups(self, value):
        if len({g["key"] for g in value}) != len(value):
            raise serializers.ValidationError("A kind of device is listed twice.")
        return value

    def validate_places(self, value):
        if len({p["id"] for p in value}) != len(value):
            raise serializers.ValidationError("A building is listed twice.")
        return value

    def validate_rules(self, value):
        unknown = sorted(set(value) - set(FIELDS))
        if unknown:
            raise serializers.ValidationError(f"Unknown field: {', '.join(unknown)[:200]}.")
        return value

    def config(self) -> Config:
        data = self.validated_data
        return Config(
            groups={g["key"]: str(g["role"].pk) if g.get("role") else None
                    for g in data["groups"]},
            rules=dict(data.get("rules") or {}),
            places={p["id"]: Place(p["name"], str(p["site"].pk) if p.get("site") else None,
                                   p["create"]) for p in data.get("places") or []},
            interfaces=data["read_interfaces"],
            modules=self.context["conn"].read_modules if data["read_modules"] is None
            else data["read_modules"],
        )


#: Connection fields the setup's Schedule step may store with it.
SCHEDULE_FIELDS = ("sync_mode", "poll_interval_minutes", "grace_days", "vrf_id", "vrf_mode")


class _SaveOptions(serializers.Serializer):
    #: False: store only; the next run comes on the schedule or by hand.
    sync = serializers.BooleanField(required=False, default=True)
    schedule = serializers.DictField(required=False)

    def validate_schedule(self, value):
        unknown = sorted(set(value) - set(SCHEDULE_FIELDS))
        if unknown:
            raise serializers.ValidationError(f"Unknown field: {', '.join(unknown)[:200]}.")
        return value


def setup_payload(conn) -> dict:
    rules = dict(conn.field_maps.values_list("field", "rule"))
    chosen = {g["key"]: g.get("role") for g in conn.groups or []}
    return {
        "setup_at": conn.setup_at,
        "groups": [{"key": k, "label": label, "read": k in chosen or not conn.setup_at,
                    "role": chosen.get(k)} for k, label in GROUPS],
        "read_interfaces": conn.read_interfaces,
        "read_modules": conn.read_modules,
        "places": [
            {"id": m.ext_id, "name": m.name, "create": m.create,
             "site": {"id": str(m.site_id), "name": m.site.name} if m.site_id else None}
            for m in conn.site_maps.select_related("site")
        ],
        "fields": [{"field": f, "label": label, "rule": rules.get(f, default)}
                   for f, (label, default) in FIELDS.items()],
    }


@transaction.atomic
def save_setup(conn, config: Config) -> None:
    """Store the setup. The next run starts over as a first one: what it
    proposes waits for a person in every mode."""
    conn = CatalystConnection.objects.select_for_update().get(pk=conn.pk)
    old = {m.ext_id: m for m in conn.site_maps.all()}
    for m in old.values():
        if m.ext_id not in config.places:
            m.delete()
    for ext_id, spot in config.places.items():
        m = old.get(ext_id) or CatalystSiteMap(
            connection=conn, tenant_id=conn.tenant_id, ext_id=ext_id)
        now = (spot.name, spot.site_id, spot.create)
        if m._state.adding or (m.name, str(m.site_id) if m.site_id else None, m.create) != now:
            m.name, m.site_id, m.create = now
            m.save()
    rows = {m.field: m for m in conn.field_maps.all()}
    for name, (_label, default) in FIELDS.items():
        row, rule = rows.get(name), config.rules.get(name, default)
        if row is None:
            if rule != default:
                CatalystFieldMap.objects.create(
                    connection=conn, tenant_id=conn.tenant_id, field=name, rule=rule)
        elif row.rule != rule:
            row.rule = rule
            row.save()
    conn.groups = [{"key": k, "role": role} for k, role in config.groups.items()]
    conn.read_interfaces, conn.read_modules = config.interfaces, config.modules
    conn.setup_at = timezone.now()
    conn.last_full_at = conn.last_sync_at = conn.retry_at = None
    conn.save()
    sync_.clear_progress(conn.pk)
    # Made under the old setup; what still holds comes back with the next run.
    CatalystChange.objects.filter(connection=conn, ignored=False).delete()


class CatalystConnectionViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    integration_keys = ("catalyst",)
    queryset = CatalystConnection.objects.select_related("tenant", "vrf").order_by("name")
    serializer_class = CatalystConnectionSerializer
    # They read the controller with the stored login, or what it answered:
    # more than seeing that a connection exists.
    rbac_action_map = {"setup": "change", "places": "change", "diagnostics": "change"}

    def get_queryset(self):
        qs = super().get_queryset()
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(address__icontains=search))
        if self.action in ("list", "retrieve"):
            qs = self._with_open_review(qs)
        return qs

    def _with_open_review(self, qs):
        tenant = self._tenant_or_403()
        request = self.request
        if not rbac.has_action(request.user, tenant, "catalystchange", "view"):
            return qs
        rows = visible_changes(request, tenant).filter(ignored=False)
        count = rows.filter(connection=OuterRef("pk")).order_by().values(
            "connection").annotate(n=Count("pk")).values("n")
        return qs.annotate(open_review=Coalesce(Subquery(count), 0))

    @extend_schema(responses=OpenApiTypes.OBJECT, request=None)
    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Sign in and report, per kind of data, whether it can be read.

        Always 200: a failed test is an answer, in ``status`` and ``error``."""
        conn = self.get_object()
        result = test_connection(conn)
        calls = result.pop("log")
        fields = {"last_test_at": timezone.now(), "last_test_status": result["status"],
                  "last_test_error": result["error"], "last_test_checks": result["checks"]}
        if result["version"]:
            fields["version"] = result["version"]
        # A queryset update: a test is not an edit, so it stays out of the
        # change log. Skipped when the connection was edited meanwhile.
        CatalystConnection.objects.filter(pk=conn.pk, updated_at=conn.updated_at).update(**fields)
        sync_.remember(conn, "test", CallLog(calls), state=result["status"])
        return Response({"ok": result["status"] != "failed", **result})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def diagnostics(self, request, pk=None):
        """A file to send with a problem report: versions, counts, calls,
        reasons and the names and types of the fields the controller answers
        with. No names, addresses, serial numbers or login."""
        body = json.dumps(report(self.get_object()), indent=2, default=str)
        out = HttpResponse(body, content_type="application/json")
        out["Content-Disposition"] = (
            f'attachment; filename="catalyst-diagnostics-{timezone.now():%Y%m%d-%H%M}.json"')
        return out

    @extend_schema(responses=OpenApiTypes.OBJECT, request=CatalystSetupSerializer)
    @action(detail=True, methods=["get", "put"])
    def setup(self, request, pk=None):
        """What is imported, which buildings are sites and who is right per
        field. ``PUT`` replaces all of it and queues a first run.

        ``schedule`` (optional) also stores the mode, interval, missing-after
        days and address VRF; ``sync: false`` stores without a run."""
        conn = self.get_object()
        if request.method == "GET":
            return Response(setup_payload(conn))
        ser = CatalystSetupSerializer(
            data=request.data, context={"request": request, "tenant": conn.tenant, "conn": conn})
        ser.is_valid(raise_exception=True)
        opts = _SaveOptions(data=request.data)
        opts.is_valid(raise_exception=True)
        schedule = opts.validated_data.get("schedule")
        with transaction.atomic():
            if schedule is not None:
                sched = self.get_serializer(conn, data=schedule, partial=True)
                sched.is_valid(raise_exception=True)
                sched.save()
            save_setup(conn, ser.config())
            if not opts.validated_data["sync"]:
                # The beat would take the reset setup as due at once: the
                # first run waits one interval, or for Sync now.
                CatalystConnection.objects.filter(pk=conn.pk).update(last_sync_at=timezone.now())
        conn = sync_._load(conn.pk)
        queued = (opts.validated_data["sync"] and not sync_.skip_reason(conn)
                  and sync_.enqueue(conn.pk, asked=True))
        return Response({**setup_payload(conn), "queued": bool(queued)})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def places(self, request, pk=None):
        """The controller's areas and buildings, each with the site it most
        likely is - same name, else same code, among the sites the reader may
        see - and how many devices are in it."""
        conn = self.get_object()
        store, note = sync_.Memory(), ""
        try:
            with CatalystClient(conn) as client:
                reader = sync_.Reader(client, Config({}, {}, {}), store, quick=True)
                reader._sites()
                store.state.update(offset=1, before="", index=0)
                tree = SiteTree(list(store.rows("sites")))
                reader.config.places = {i: Place("") for i in tree.tops()}
                try:
                    reader._assigned()
                except CatalystError as exc:
                    # The tree is read: the step goes on without counts.
                    note = str(exc)
        except CatalystError as exc:
            return _remote_error(exc)
        counts: Counter = Counter()
        for spot in {r["d"]: r["s"] for r in store.rows("assigned")}.values():
            counts.update(tree.chain(spot))
        sites = rbac.restrict_queryset(
            Site.objects.filter(tenant=conn.tenant), request.user, conn.tenant, "site", "view")
        by_name, by_code = {}, {}
        for pk_, name, code in sites.order_by("name").values_list("id", "name", "code"):
            site = {"id": str(pk_), "name": name}
            by_name.setdefault(name.casefold(), site)
            if code:
                by_code.setdefault(code.casefold(), site)
        rows = []
        for n in tree.places()[:MAX_PLACES]:
            key = n["name"].casefold()
            match = by_name.get(key) or by_code.get(key)
            rows.append({"id": n["id"], "name": n["name"], "path": tree.path(n["id"]),
                         "parent": n["parent"], "type": n["type"], "match": match,
                         "devices": counts[n["id"]]})
        return Response({"places": rows, "counted": not note, "note": note,
                         "truncated": len(tree.places()) > MAX_PLACES})

    @extend_schema(responses=OpenApiTypes.OBJECT, request=CatalystSetupSerializer)
    @action(detail=True, methods=["post"])
    def preview(self, request, pk=None):
        """What a first run with this setup would propose. Writes nothing."""
        conn = self.get_object()
        ser = CatalystSetupSerializer(
            data=request.data, context={"request": request, "tenant": conn.tenant, "conn": conn})
        ser.is_valid(raise_exception=True)
        return _preview(conn, ser.config(), request)

    @extend_schema(responses=OpenApiTypes.OBJECT, request=None)
    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Queue a run now. ``queued`` is false when one is under way."""
        conn = self.get_object()
        why = {
            "gone-or-disabled": "The connection is disabled.",
            "not-set-up": "Finish the import setup first.",
        }.get(sync_.skip_reason(conn), "")
        if why:
            return Response({"detail": why}, status=400)
        # A run asked for by hand does not wait.
        CatalystConnection.objects.filter(pk=conn.pk).update(retry_at=None)
        return Response({"queued": sync_.enqueue(conn.pk, asked=True)}, status=202)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def accepting(self, request, pk=None):
        """The accept that is going on, else the last one, whoever started it;
        ``run`` is null without one. ``?ids=1`` adds the changes it has not
        come to."""
        conn = self.get_object()
        if not rbac.has_action(request.user, conn.tenant, "catalystchange", "view"):
            raise PermissionDenied
        run = runs_.latest(conn.pk)
        out = {"run": runs_.run_status(run, request) if run else None}
        if request.query_params.get("ids"):
            out["ids"] = runs_.remaining(run) if run else []
        return Response(out)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def runs(self, request, pk=None):
        """The recent runs, newest first. The devices a run could not use are
        named for those who may see the whole review list."""
        conn = self.get_object()
        names = rbac.has_unscoped_action(request.user, conn.tenant, "catalystchange", "view")
        return Response({"results": [
            {"id": str(r.pk), "started_at": r.started_at, "finished_at": r.finished_at,
             "state": r.state, "counts": r.counts, "error": r.error,
             "problems": r.problems if names else [], "problem_count": len(r.problems or [])}
            for r in CatalystRun.objects.filter(connection=conn)[:sync_.KEEP_RUNS]
        ]})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def models(self, request, pk=None):
        """Models the last run found no device type for, less those that have
        one by now."""
        conn = self.get_object()
        types, modules = TypeIndex(conn.tenant), ModuleCatalog(conn.tenant)

        def known(row) -> bool:
            model = row.get("model") or ""
            if row.get("kind") == "module":
                return modules.match(model) is not None
            return bool(types.match(row.get("manufacturer") or "", [model])
                        or types.match("", [model]))

        return Response({"results": [
            {"kind": "device", **m} for m in conn.unmatched_models if not known(m)]})


def _preview(conn, config: Config, request) -> Response:
    store, calls, stopped = sync_.Memory(), CallLog(), False
    try:
        with CatalystClient(conn, budget=PREVIEW_BUDGET, log=calls) as client:
            reader = sync_.Reader(client, config, store, quick=True)
            try:
                read = reader.run()
            except CatalystError as exc:
                # A large inventory runs out of time: show what was read.
                if exc.code != "timeout" or not any(store.rows("devices")):
                    raise
                stopped, read = True, reader._inventory()
    except CatalystError as exc:
        sync_.remember(conn, "preview", calls, state="failed", code=exc.code)
        return _remote_error(exc)
    planner = Planner(conn, config, read)
    outcomes = planner.outcomes()
    sync_.remember(conn, "preview", calls, state="stopped" if stopped else "ok")
    quiet = ("Kind not chosen", "Building left out")
    shown = [o for o in outcomes if o.kind != "same" and o.reason not in quiet][:PREVIEW_ROWS]
    devices = dict(rbac.restrict_queryset(
        Device.objects.filter(tenant=conn.tenant, pk__in=[o.device_id for o in shown
                                                          if o.device_id]),
        request.user, conn.tenant, "device", "view").values_list("id", "name"))
    problems = store.state.get("problems") or {}
    return Response({
        "counts": {k: planner.counts[k] for k in
                   ("read", "new", "link", "update", "ambiguous", "same", "skipped",
                    "not_chosen", "left_out")},
        "skipped_by": {r: n for r, n in planner.skipped.most_common(20) if r not in quiet},
        "sites": sum(1 for p in config.places.values() if p.create and not p.site_id),
        "no_site": sum(1 for o in outcomes if o.kind == "new" and o.needs_choice),
        "stopped": stopped,
        "not_read": sorted(problems),
        "truncated": len(shown) >= PREVIEW_ROWS,
        "unmatched_models": planner.unmatched_models(),
        "rows": [_preview_row(o, devices) for o in shown],
    })


def _preview_row(o, devices) -> dict:
    values, visible = o.detail.get("values") or {}, o.device_id in devices
    return {
        "key": o.unit.key, "name": o.unit.name, "kind": o.kind,
        "reason": o.reason or o.detail.get("reason") or "",
        "notes": o.detail.get("notes") or [],
        "device": {"id": str(o.device_id), "name": devices[o.device_id]} if visible else None,
        "site": (values.get("site") or {}).get("label") or o.detail.get("waits_for_name") or "",
        "device_type": (values.get("device_type") or {}).get("label", ""),
        "model": o.unit.model, "serial": o.unit.serial,
        "stack": (values.get("stack") or {}).get("label", ""),
        "fields": [e["label"] for e in o.detail.get("entries") or []] if visible else [],
    }


# ─── Review list ─────────────────────────────────────────────────────────────


class CatalystChangeSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    device = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    info = serializers.SerializerMethodField()
    notes = serializers.SerializerMethodField()
    reason = serializers.SerializerMethodField()
    matched_by = serializers.SerializerMethodField()
    waits_for = serializers.SerializerMethodField()
    missing_since = serializers.SerializerMethodField()
    proposed_status = serializers.SerializerMethodField()
    values = serializers.SerializerMethodField()
    entries = serializers.SerializerMethodField()
    candidates = serializers.SerializerMethodField()
    stack = serializers.SerializerMethodField()
    interface_count = serializers.SerializerMethodField()
    #: The interfaces an accept adds or changes; only on a single row.
    interfaces = serializers.SerializerMethodField()
    #: What is known about each empty bay; only on a single row.
    modules = serializers.SerializerMethodField()
    version = serializers.SerializerMethodField()

    def get_device(self, obj) -> dict | None:
        return {"id": str(obj.device_id), "name": obj.device.name} if obj.device_id else None

    def get_site(self, obj) -> dict | None:
        """The device's own site, or the one a new device would get."""
        site = obj.device.site if obj.device_id else obj.site
        return {"id": str(site.pk), "name": site.name} if site else None

    def get_info(self, obj) -> dict:
        return obj.detail.get("info") or {}

    def get_notes(self, obj) -> list[str]:
        return obj.detail.get("notes") or []

    def get_reason(self, obj) -> str:
        return obj.detail.get("reason") or ""

    def get_matched_by(self, obj) -> str:
        return dict(CatalystLink.MATCH_CHOICES).get(obj.detail.get("matched_by"), "")

    def get_waits_for(self, obj) -> str:
        return "" if obj.site_id else obj.detail.get("waits_for_name") or ""

    def get_missing_since(self, obj) -> str | None:
        return obj.detail.get("since")

    def get_proposed_status(self, obj) -> dict | None:
        return obj.detail.get("status")

    def get_values(self, obj) -> dict:
        return obj.detail.get("values") or {}

    def get_entries(self, obj) -> list[dict]:
        return obj.detail.get("entries") or []

    def get_candidates(self, obj) -> list[dict]:
        seen = self.context.get("candidates") or {}
        return [{"id": c, "name": seen[c]} for c in obj.detail.get("candidates") or []
                if c in seen]

    def get_stack(self, obj) -> dict | None:
        return obj.detail.get("stack")

    def get_interface_count(self, obj) -> int:
        return len(obj.detail.get("ports") or [])

    def get_interfaces(self, obj) -> dict | None:
        return self.context.get("interfaces")

    def get_modules(self, obj) -> list[dict] | None:
        return self.context.get("modules")

    def get_version(self, obj) -> str:
        return apply_.shown_version(obj)

    class Meta:
        model = CatalystChange
        fields = ["id", "connection", "kind", "kind_display", "name", "device", "site", "info",
                  "notes", "reason", "matched_by", "waits_for", "missing_since",
                  "proposed_status", "values", "entries", "candidates", "stack",
                  "interface_count", "interfaces", "modules", "version", "needs_choice", "ignored",
                  "error", "created_at", "updated_at"]
        read_only_fields = fields


class _BayPicks(serializers.DictField):
    """Which module type goes in which bay, among those the caller may see."""

    child = serializers.CharField(max_length=36, allow_blank=True)

    def to_internal_value(self, data):
        picks = super().to_internal_value(data)
        if len(picks) > 200:
            raise serializers.ValidationError("Too many bays.")
        ids = {_uuid(v, "modules") for v in picks.values() if v}
        if ids - set(visible_module_types(self.context["request"]).filter(
                pk__in=ids).values_list("pk", flat=True)):
            raise serializers.ValidationError("Unknown module type.")
        return picks


class _AcceptSerializer(serializers.Serializer):
    version = serializers.CharField(max_length=64)
    choices = serializers.DictField(
        child=serializers.ChoiceField(choices=[apply_.DANBYTE, apply_.CATALYST]), required=False)
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), required=False, allow_null=True)
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=DeviceRole.objects.all(), required=False, allow_null=True)
    device_type_id = TenantScopedPrimaryKeyRelatedField(
        source="device_type", queryset=DeviceType.objects.all(), required=False, allow_null=True)
    #: For a missing device: the status it gets; null leaves it as it is.
    status_id = TenantScopedPrimaryKeyRelatedField(
        source="status", queryset=Status.objects.all(), required=False, allow_null=True)

    #: ``{bay: module type id, or "" to leave it empty}``. A bay left out gets
    #: what was worked out for it.
    modules = _BayPicks(required=False)

    def validate_status_id(self, value):
        if value is not None and not status_offered(value, Device):
            raise serializers.ValidationError("This status is not for devices.")
        return value


class _PickSerializer(serializers.Serializer):
    #: Null: none of them, it is a new device.
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), allow_null=True)


class _ModelsSerializer(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=False, max_length=MAX_ASKED)


class _AcceptSelectedSerializer(serializers.Serializer):
    #: Hand more than a few to a background run.
    background = serializers.BooleanField(required=False, default=False)
    #: ``{device type id: {bay: module type id or ""}}``: the answer for every
    #: device of that type in the batch. Left out: only what is certain, and
    #: what was chosen for the type before.
    modules = serializers.DictField(child=_BayPicks(), required=False)

    def validate_modules(self, value):
        if len(value) > 500:
            raise serializers.ValidationError("Too many device types.")
        return {str(_uuid(k, "modules")): v for k, v in value.items()}


class _IdsSerializer(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=False, max_length=MAX_BULK)


class CatalystChangeViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """The review list: accept, ignore, restore. Rows come from a run."""

    integration_keys = ("catalyst",)
    http_method_names = ["get", "post", "head", "options"]
    queryset = CatalystChange.objects.select_related(
        "connection", "device__site", "site").order_by("kind", "name", "id")
    serializer_class = CatalystChangeSerializer

    def create(self, request, *args, **kwargs):
        raise MethodNotAllowed("POST")

    def get_queryset(self):
        qs = super().get_queryset()
        tenant = self._tenant_or_403()
        if not self.request.user.is_superuser:
            # A row shows the device's values: it takes seeing the device.
            qs = qs.filter(Q(device=None) | Q(
                device__in=_visible_devices(self.request, tenant).values("pk")))
        if self.action not in ("list", "counts"):
            return qs
        params = self.request.query_params
        for key in ("connection", "device", "site"):
            if params.get(key):
                qs = qs.filter(**{f"{key}_id": _uuid(params[key], key)})
        if self.action == "counts":
            return qs
        if params.get("kind"):
            qs = qs.filter(kind__in=params["kind"].split(","))
        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(name__icontains=search)
        return qs.filter(ignored=params.get("ignored") in ("1", "true"))

    def _named(self, rows) -> dict:
        """The possible devices of unclear matches the reader may see."""
        ids = {c for row in rows for c in row.detail.get("candidates") or []}
        if not ids:
            return {}
        return {str(pk): name for pk, name in _visible_devices(
            self.request, self._tenant_or_403()).filter(pk__in=ids).values_list("id", "name")}

    def list(self, request, *args, **kwargs):
        rows = self.paginate_queryset(self.filter_queryset(self.get_queryset()))
        ser = self.get_serializer(rows, many=True, context={
            **self.get_serializer_context(), "candidates": self._named(rows)})
        return self.get_paginated_response(ser.data)

    def _one(self, change) -> dict:
        """The row with both sides as they are at this moment."""
        rules = apply_.rules_of(change.connection)
        modules = Modules(change.connection)
        if change.kind in (CatalystChange.LINK, CatalystChange.UPDATE):
            entries = apply_.live_entries(change, rules, modules)
            change.detail = {**change.detail, "entries": entries}
            change.needs_choice = apply_.needs_choice(entries)
        return self.get_serializer(change, context={
            **self.get_serializer_context(), "candidates": self._named([change]),
            "interfaces": apply_.port_list(change, rules),
            "modules": apply_.bay_list(
                change, modules, set(map(str, visible_module_types(
                    self.request).values_list("pk", flat=True))))}).data

    def retrieve(self, request, *args, **kwargs):
        return Response(self._one(self.get_object()))

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def counts(self, request):
        """Open rows per kind, and how many are ignored."""
        out = {k: 0 for k, _ in CatalystChange.KIND_CHOICES}
        ignored = 0
        for row in self.get_queryset().order_by().values("kind", "ignored").annotate(
            n=Count("pk")):
            if row["ignored"]:
                ignored += row["n"]
            else:
                out[row["kind"]] += row["n"]
        return Response({"open": sum(out.values()), "ignored": ignored, "kinds": out})

    @extend_schema(request=_AcceptSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        """Apply one change. ``version`` is the one the row was shown with: a
        value that moved since answers 409 with the row as it is now."""
        change = self.get_object()
        ser = _AcceptSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        picks = {k: data[k].pk if data[k] else None
                 for k in ("site", "role", "device_type", "status") if k in data}
        try:
            detail = apply_.accept(
                change.pk, tenant=self._tenant_or_403(), user=request.user, request=request,
                shown=data["version"], choices=data.get("choices"), picks=picks,
                bays=data.get("modules"), single=True)
        except apply_.Gone as exc:
            return Response({"detail": str(exc)}, status=404)
        except apply_.Moved as exc:
            now = self.get_queryset().filter(pk=change.pk).first()
            return Response({"detail": str(exc), "code": "changed",
                             "change": self._one(now) if now else None}, status=409)
        except apply_.Refused as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({"ok": True, "detail": detail})

    @extend_schema(request=_PickSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def pick(self, request, pk=None):
        """Say which device the record is, or with a null ``device_id`` that it
        is a new one. Answers the row to compare; nothing changes until it is
        accepted."""
        change = self.get_object()
        ser = _PickSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        tenant = self._tenant_or_403()
        device = ser.validated_data["device"]
        if device is not None:
            device = _visible_devices(request, tenant).filter(pk=device.pk).first()
            if device is None:
                raise serializers.ValidationError({"device_id": "Unknown device."})
        try:
            change = apply_.pick(change.pk, device, tenant=tenant, user=request.user)
        except apply_.Gone as exc:
            return Response({"detail": str(exc)}, status=404)
        except apply_.Refused as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(self._one(change))

    def _selected(self, request) -> list:
        """The chosen rows the caller may change, new sites first."""
        ser = _IdsSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        rows = list(self.get_queryset().filter(pk__in=ser.validated_data["ids"]))
        return sorted(rows, key=lambda c: (c.kind != CatalystChange.SITE, c.name))

    @extend_schema(request=_IdsSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="accept-selected")
    def accept_selected(self, request):
        """Accept up to 50 rows, each on its own. Rows that need a choice are
        left alone and counted in ``needs_choice``; ``left`` lists the ids a
        slow batch did not get to.

        With ``background`` up to 10,000 rows of one connection: more than 10
        go to a background run (``202`` with ``run``), and ``409`` when the
        connection has one already."""
        ask = _AcceptSelectedSerializer(data=request.data, context={"request": request})
        ask.is_valid(raise_exception=True)
        bays = ask.validated_data.get("modules")
        if ask.validated_data["background"]:
            handed = self._hand_over(request, bays)
            if handed is not None:
                return handed
        tenant, stop = self._tenant_or_403(), time.monotonic() + BULK_SECONDS
        shared: dict = {}
        out = {"accepted": 0, "needs_choice": 0, "failed": [], "left": []}
        for change in self._selected(request):
            if time.monotonic() > stop:
                out["left"].append(str(change.pk))
                continue
            try:
                if change.needs_choice:
                    raise apply_.NeedsChoice("")
                if change.connection_id not in shared:
                    if bays:
                        apply_.remember_modules(change.connection_id, tenant, bays)
                    shared[change.connection_id] = Modules(
                        CatalystConnection.objects.get(pk=change.connection_id))
                apply_.accept(change.pk, tenant=tenant, user=request.user, request=request,
                              bays=bays, modules=shared[change.connection_id])
                out["accepted"] += 1
            except apply_.NeedsChoice:
                out["needs_choice"] += 1
            except apply_.Gone:
                continue  # somebody else was quicker
            except apply_.Refused as exc:
                CatalystChange.objects.filter(pk=change.pk).update(error=str(exc)[:500])
                out["failed"].append(
                    {"id": str(change.pk), "name": change.name, "detail": str(exc)})
        return Response(out)

    def _hand_over(self, request, bays) -> Response | None:
        ser = _ModelsSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ids = list(dict.fromkeys(ser.validated_data["ids"]))
        if len(ids) <= runs_.DIRECT:
            return None
        rows = list(self.get_queryset().filter(pk__in=ids, ignored=False).select_related(None)
                    .values_list("pk", "kind", "name", "connection_id"))
        if not rows:
            return Response({"accepted": 0, "needs_choice": 0, "failed": [], "left": []})
        if len({r[3] for r in rows}) > 1:
            raise serializers.ValidationError({"ids": "Changes of one connection at a time."})
        # New sites first: the devices wait for them.
        rows.sort(key=lambda r: (r[1] != CatalystChange.SITE, r[2], str(r[0])))
        conn = CatalystConnection.objects.select_related("tenant").get(pk=rows[0][3])
        try:
            run = runs_.start(request, conn, [str(r[0]) for r in rows], bays)
        except runs_.Going as exc:
            return Response({"detail": str(exc), "code": "accepting",
                             "run": runs_.run_status(exc.run, request)}, status=409)
        except QueueDown:
            return Response({"detail": "The job queue can't be reached. Try again in a minute."},
                            status=503)
        except KeyReused:
            return Response({"detail": KEY_REUSED}, status=409)
        if bays:
            apply_.remember_modules(conn.pk, conn.tenant, bays)
        return Response({"run": runs_.run_status(run, request)}, status=202)

    @extend_schema(request=_ModelsSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="module-models")
    def module_models(self, request):
        """What accepting these rows asks about modules: one entry per device
        type with bays, with what is known already and the types that fit.
        Changes nothing."""
        ser = _ModelsSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        rows = list(self.get_queryset().filter(
            pk__in=ser.validated_data["ids"], ignored=False,
            kind__in=(CatalystChange.NEW, CatalystChange.LINK, CatalystChange.UPDATE),
        ).order_by("connection_id"))
        left = {(c, k): (kept or {}).get("bays_left") for c, k, kept in
                CatalystLink.objects.filter(connection_id__in={r.connection_id for r in rows})
                .exclude(kept={}).values_list("connection_id", "key", "kept")}
        for row in rows:
            row.bays_left = left.get((row.connection_id, row.key))
        visible = set(map(str, visible_module_types(request).values_list("pk", flat=True)))
        by_conn: dict = {}
        for row in rows:
            if row.connection.read_modules:
                by_conn.setdefault(row.connection_id, []).append(row)
        models = [m for found in by_conn.values() for m in models_of(
            found, Modules(found[0].connection), visible=visible)]
        names = {str(pk): name for pk, name in DeviceType.objects.filter(
            tenant=self._tenant_or_403(), pk__in=[m["device_type"] for m in models],
        ).values_list("id", "name")}
        return Response({"models": [
            {**m, "device_type": {"id": m["device_type"], "name": names.get(m["device_type"], "")}}
            for m in models]})

    @extend_schema(request=_IdsSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="ignore-selected")
    def ignore_selected(self, request):
        """Ignore up to 50 rows until the controller's value changes."""
        rows = self._selected(request)
        for change in rows:
            apply_.ignore(change)
        return Response({"ignored": len(rows)})

    @extend_schema(request=_IdsSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="restore-selected")
    def restore_selected(self, request):
        rows = self._selected(request)
        for change in rows:
            apply_.restore(change)
        return Response({"restored": len(rows)})


# ─── Linked devices ──────────────────────────────────────────────────────────


class CatalystLinkSerializer(serializers.ModelSerializer):
    connection_name = serializers.CharField(source="connection.name", read_only=True)
    device = serializers.SerializerMethodField()
    matched_by_display = serializers.CharField(source="get_matched_by_display", read_only=True)
    last_sync_at = serializers.DateTimeField(source="connection.last_sync_at", read_only=True)

    site = serializers.SerializerMethodField()
    device_type = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    stack = serializers.SerializerMethodField()

    def get_device(self, obj) -> dict | None:
        return {"id": str(obj.device_id), "name": obj.device.name} if obj.device_id else None

    def get_site(self, obj) -> dict | None:
        site = obj.device.site
        return {"id": str(site.pk), "name": site.name} if site else None

    def get_device_type(self, obj) -> dict | None:
        found = obj.device.device_type
        return {"id": str(found.pk), "name": found.model} if found else None

    def get_role(self, obj) -> dict | None:
        r = obj.device.role
        return {"id": str(r.pk), "name": r.name, "color": r.color, "icon": r.icon} if r else None

    def get_stack(self, obj) -> dict | None:
        found = obj.device.virtual_chassis
        return {"id": str(found.pk), "name": found.name} if found else None

    class Meta:
        model = CatalystLink
        fields = ["id", "connection", "connection_name", "name", "member", "device",
                  "site", "device_type", "role", "stack", "reachable",
                  "matched_by", "matched_by_display", "last_seen_at", "missing_since",
                  "last_sync_at", "created_at"]
        read_only_fields = fields


class CatalystLinkViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Which device each controller record is. Deleting a link leaves both
    sides as they are."""

    integration_keys = ("catalyst",)
    http_method_names = ["get", "delete", "head", "options"]
    queryset = CatalystLink.objects.select_related(
        "connection", "device__site", "device__device_type", "device__role",
        "device__virtual_chassis").order_by("name", "id")
    serializer_class = CatalystLinkSerializer

    def get_queryset(self):
        # A link whose device was deleted is only the sync's memory of it.
        qs = super().get_queryset().filter(device__isnull=False)
        if not self.request.user.is_superuser:
            qs = qs.filter(device__in=_visible_devices(
                self.request, self._tenant_or_403()).values("pk"))
        params = self.request.query_params
        for key in ("connection", "device"):
            if params.get(key):
                qs = qs.filter(**{f"{key}_id": _uuid(params[key], key)})
        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(device__name__icontains=search))
        return qs

    @transaction.atomic
    def perform_destroy(self, instance):
        CatalystChange.objects.filter(
            connection_id=instance.connection_id, key=instance.key).delete()
        instance.delete()

