"""The ServiceNow import's API: guided setup, preview, review list, links.

The connection's own actions are mixed into its viewset; the review list and
the linked records have their own. Proposals are only ever made by a run.
"""
from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import DateTimeField, Q, Value
from django.db.models.functions import Greatest
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied
from rest_framework.response import Response

from api.models import Device, DeviceRole, DeviceType, Site
from api.serializers import TenantScopedPrimaryKeyRelatedField
from api.viewsets import TenantScopedViewSet
from auth_api import rbac
from core.models import Tag
from customization.models import CUSTOM_FIELD_TYPES, CustomField

from . import servicenow_apply as apply_
from . import servicenow_assets as assets_
from . import servicenow_custom as custom
from . import servicenow_runs as runs_
from .accept_runs import SERVICENOW, AcceptingActions, going, hand_over
from .models import (
    ServiceNowChange,
    ServiceNowConnection,
    ServiceNowFieldMap,
    ServiceNowLink,
    ServiceNowLocationMap,
)
from .servicenow_client import (
    ServiceNowClient,
    ServiceNowError,
    list_columns,
    record_url,
    valid_sys_id,
    valid_table,
)
from .servicenow_fields import CF_PREFIX, FIELDS, KEEP, TAG_PREFIX, TypeIndex, clean
from .servicenow_plan import (
    UNREADABLE,
    ImportConfig,
    LocationTree,
    Place,
    Planner,
    count_locations,
)
from .servicenow_sync import enqueue, skip_reason
from .toggles import IntegrationToggleMixin

#: CI classes offered in the setup; others are typed in.
TABLES = (
    ("cmdb_ci_netgear", "Network gear"),
    ("cmdb_ci_server", "Servers"),
)
#: ServiceNow's own labels of the columns read into device fields.
COLUMN_LABELS = {
    "name": "Name", "serial_number": "Serial number", "asset_tag": "Asset tag",
    "model_id": "Model", "location": "Location", "ip_address": "IP address",
    "short_description": "Description",
}
MAX_TABLES = 20
MAX_PLACES = 5000
#: Below gunicorn's default 60 s: the preview runs inside a request.
PREVIEW_BUDGET = 40
PREVIEW_ROWS = 1000
#: One accept takes tens of milliseconds; this many fit in a request.
MAX_BULK = 100


def _remote_error(exc: ServiceNowError) -> Response:
    return Response(
        {"detail": str(exc), "code": exc.code, "retry_after": exc.retry_after}, status=502)


# ─── Setup ───────────────────────────────────────────────────────────────────


class _TableSerializer(serializers.Serializer):
    table = serializers.CharField(max_length=80)
    label = serializers.CharField(max_length=80, required=False, allow_blank=True)
    role = TenantScopedPrimaryKeyRelatedField(
        queryset=DeviceRole.objects.all(), required=False, allow_null=True)

    def validate_table(self, value):
        if not valid_table(value) or not value.startswith(("cmdb_ci_", "u_", "x_")):
            raise serializers.ValidationError("Give a CI table, e.g. cmdb_ci_netgear.")
        return value


class _PlaceSerializer(serializers.Serializer):
    sys_id = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=255)
    site = TenantScopedPrimaryKeyRelatedField(
        queryset=Site.objects.all(), required=False, allow_null=True)
    create = serializers.BooleanField(required=False, default=False)

    def validate_sys_id(self, value):
        if not valid_sys_id(value):
            raise serializers.ValidationError("Not a ServiceNow record id.")
        return value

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


def visible_fields(request, tenant):
    """The custom fields the reader may see that a column can go into."""
    return rbac.restrict_queryset(
        CustomField.objects.filter(tenant=tenant, type__in=custom.TARGET_TYPES),
        request.user, tenant, "customfield", "view")


class _NewFieldSerializer(serializers.Serializer):
    key = serializers.SlugField(max_length=64)
    label = serializers.CharField(max_length=128)
    type = serializers.ChoiceField(choices=custom.TYPES)


class _ColumnSerializer(serializers.Serializer):
    column = serializers.RegexField(r"^[a-z][a-z0-9_]{0,159}$", max_length=160)
    label = serializers.CharField(max_length=128, required=False, allow_blank=True)
    rule = serializers.ChoiceField(
        choices=ServiceNowFieldMap.RULE_CHOICES, required=False, default=KEEP)
    custom_field = TenantScopedPrimaryKeyRelatedField(
        queryset=CustomField.objects.all(), required=False, allow_null=True)
    create = _NewFieldSerializer(required=False, allow_null=True)
    #: Into a tag instead of a custom field, with ``prefix`` before the value.
    tag = serializers.BooleanField(required=False, default=False)
    prefix = serializers.CharField(
        max_length=custom.TAG_PREFIX_LIMIT, required=False, allow_blank=True, trim_whitespace=False)
    #: ServiceNow's choice labels. A select field gains the ones it lacks.
    choices = serializers.ListField(
        child=serializers.CharField(max_length=255, allow_blank=True), required=False,
        max_length=custom.MAX_CHOICES)

    def validate_column(self, value):
        if value in custom.TAKEN:
            raise serializers.ValidationError("This column is imported already.")
        return value

    def validate_label(self, value):
        return clean(value, 128)

    def validate_prefix(self, value):
        # Inner spaces stay, a trailing one too: "Category: " + "Hardware".
        text = clean(value, custom.TAG_PREFIX_LIMIT)
        return f"{text} " if text and value[-1:].isspace() else text

    def validate(self, attrs):
        target, made = attrs.get("custom_field"), attrs.get("create")
        if attrs.get("tag"):
            if target or made:
                raise serializers.ValidationError("A tag column has no custom field.")
            attrs["rule"] = ServiceNowFieldMap.TAKE
            return attrs
        if bool(target) == bool(made):
            raise serializers.ValidationError("Pick a custom field, or create one.")
        if target is not None:
            request = self.context["request"]
            if not visible_fields(request, target.tenant).filter(pk=target.pk).exists():
                raise serializers.ValidationError({"custom_field": "Unknown custom field."})
        if made and made["type"] == "select" and not any(
            c.strip() for c in attrs.get("choices") or []
        ):
            raise serializers.ValidationError({"choices": (
                f"{made['label'] or attrs['column']}: a choice field needs at least one choice.")})
        return attrs


class _AssetCategorySerializer(serializers.Serializer):
    sys_id = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=100)
    ci_class = serializers.CharField(max_length=80, required=False, allow_blank=True)

    def validate_sys_id(self, value):
        if not valid_sys_id(value):
            raise serializers.ValidationError("Not a ServiceNow record id.")
        return value


class ImportSetupSerializer(serializers.Serializer):
    tables = _TableSerializer(many=True, allow_empty=False, max_length=MAX_TABLES)
    #: The asset model categories to read; none: no assets.
    assets = _AssetCategorySerializer(many=True, required=False,
                                      max_length=assets_.MAX_CATEGORIES)
    locations = _PlaceSerializer(many=True, required=False, max_length=MAX_PLACES)
    rules = serializers.DictField(
        child=serializers.ChoiceField(choices=ServiceNowFieldMap.RULE_CHOICES), required=False)
    columns = _ColumnSerializer(many=True, required=False, max_length=custom.MAX_COLUMNS)

    def validate_columns(self, value):
        if len({c["column"] for c in value}) != len(value):
            raise serializers.ValidationError("A column is listed twice.")
        targets = [c["custom_field"].pk if c.get("custom_field") else c["create"]["key"]
                   for c in value if not c.get("tag")]
        if len(set(targets)) != len(targets):
            raise serializers.ValidationError("Two columns go into one custom field.")
        return value

    def validate_tables(self, value):
        if len({t["table"] for t in value}) != len(value):
            raise serializers.ValidationError("A table is listed twice.")
        return value

    def validate_assets(self, value):
        if len({a["sys_id"] for a in value}) != len(value):
            raise serializers.ValidationError("A category is listed twice.")
        return value

    def validate_locations(self, value):
        if len({p["sys_id"] for p in value}) != len(value):
            raise serializers.ValidationError("A location is listed twice.")
        return value

    def validate_rules(self, value):
        unknown = sorted(set(value) - set(FIELDS))
        if unknown:
            raise serializers.ValidationError(f"Unknown field: {', '.join(unknown)[:200]}.")
        return value

    def config(self) -> ImportConfig:
        data = self.validated_data
        labels = dict(TABLES)
        return ImportConfig(
            tables=[
                {"table": t["table"], "label": labels.get(t["table"]) or clean(
                    t.get("label"), 80) or t["table"],
                 "role": str(t["role"].pk) if t.get("role") else None}
                for t in data["tables"]
            ],
            rules={f: r for f, r in (data.get("rules") or {}).items() if r != KEEP},
            places={
                p["sys_id"]: Place(p["name"], str(p["site"].pk) if p.get("site") else None,
                                   p["create"])
                for p in data.get("locations") or []
            },
            columns=[custom.draft_spec(self.context["tenant"], c)
                     for c in data.get("columns") or []],
            assets=[{"sys_id": a["sys_id"], "name": clean(a["name"], 100),
                     "ci_class": clean(a.get("ci_class"), 80)}
                    for a in data.get("assets") or []],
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
    return {
        "setup_at": conn.setup_at,
        "offered_tables": [{"table": t, "label": label} for t, label in TABLES],
        "tables": conn.import_tables,
        "assets": conn.import_assets,
        "locations": [
            {"sys_id": m.sys_id, "name": m.name, "create": m.create,
             "site": {"id": str(m.site_id), "name": m.site.name} if m.site_id else None}
            for m in conn.location_maps.select_related("site")
        ],
        "fields": [
            {"field": f, "label": label, "column": column,
             "column_label": COLUMN_LABELS.get(column, column), "rule": rules.get(f, KEEP)}
            for f, (label, column) in FIELDS.items()
        ],
        "columns": [
            {"column": m.column, "label": m.label, "rule": m.rule,
             "custom_field": custom.field_row(m.custom_field) if m.custom_field else None,
             "tag": m.custom_field is None, "prefix": m.tag_prefix,
             "new_choices": m.new_choices}
            for m in conn.column_maps.select_related("custom_field")
        ],
    }


def check_field_rights(request, tenant, config: ImportConfig) -> None:
    """Making a custom field takes the right to add one for the whole tenant;
    adding choices or devices to one takes the right to change it."""
    for spec in config.columns:
        if spec.tag:
            continue  # tags are made, with the accepting person's rights, on accept
        if spec.creating:
            if not rbac.has_unscoped_action(request.user, tenant, "customfield", "add"):
                raise PermissionDenied(f"You may not add custom fields: {spec.field.label}.")
        elif (spec.new_choices or spec.adds_device) and not rbac.can_act_on(
            request.user, tenant, "customfield", "change", spec.field
        ):
            raise PermissionDenied(f"You may not change the custom field {spec.field.label}.")


@transaction.atomic
def save_setup(conn, config: ImportConfig, request=None) -> None:
    """Store the setup. The next run starts over as a first one: it reads
    everything, and what it proposes waits for a person in every mode."""
    conn = ServiceNowConnection.objects.select_for_update().get(pk=conn.pk)
    made = custom.save_fields(conn, config.columns, request)
    old = {m.sys_id: m for m in conn.location_maps.all()}
    for m in old.values():
        if m.sys_id not in config.places:
            m.delete()
    for sys_id, spot in config.places.items():
        m = old.get(sys_id) or ServiceNowLocationMap(
            connection=conn, tenant_id=conn.tenant_id, sys_id=sys_id)
        now = (spot.name, spot.site_id, spot.create)
        if m._state.adding or (m.name, str(m.site_id) if m.site_id else None, m.create) != now:
            m.name, m.site_id, m.create = now
            m.save()
    rules = {m.field: m for m in conn.field_maps.all()}
    for name in FIELDS:
        row, rule = rules.get(name), config.rules.get(name, KEEP)
        if row is None and rule != KEEP:
            ServiceNowFieldMap.objects.create(
                connection=conn, tenant_id=conn.tenant_id, field=name, rule=rule)
        elif row is not None and row.rule != rule:
            row.rule = rule
            row.save()
    conn.import_tables = config.tables
    conn.import_assets = config.assets
    conn.setup_at = timezone.now()
    # Handed to the next run's record, with what that run makes.
    conn.setup_made = [*(conn.setup_made or []), *made][-runs_.MAX_MADE:]
    conn.last_full_at = conn.synced_through = conn.last_sync_at = None
    conn.save()
    # Made under the old setup; what still holds comes back with the next run.
    ServiceNowChange.objects.filter(connection=conn, ignored=False).delete()


class ServiceNowImportActions(AcceptingActions):
    """Setup, preview and sync of one connection."""

    accept_source = SERVICENOW

    @extend_schema(responses=OpenApiTypes.OBJECT, request=ImportSetupSerializer)
    @action(detail=True, methods=["get", "put"])
    def setup(self, request, pk=None):
        """What is imported, which locations are sites, and who is right per
        field. ``PUT`` replaces all of it and queues a first run.

        ``schedule`` (optional) also stores the connection's mode, interval,
        missing-after days and address VRF; ``sync: false`` stores without
        queueing a run. Leaving both out keeps the old behaviour."""
        conn = self.get_object()
        if request.method == "PUT":
            ser = ImportSetupSerializer(
            data=request.data, context={"request": request, "tenant": conn.tenant})
            ser.is_valid(raise_exception=True)
            opts = _SaveOptions(data=request.data)
            opts.is_valid(raise_exception=True)
            schedule = opts.validated_data.get("schedule")
            sched = None
            if schedule is not None:
                sched = self.get_serializer(conn, data=schedule, partial=True)
                sched.is_valid(raise_exception=True)
            config = ser.config()
            check_field_rights(request, conn.tenant, config)
            with transaction.atomic():
                if sched is not None:
                    # First: save_setup reads the row again and saves it whole.
                    sched.save()
                save_setup(conn, config, request)
                sync = opts.validated_data["sync"]
                # Read by a run this save stops: it starts again only if asked.
                ServiceNowConnection.objects.filter(pk=conn.pk).update(setup_sync=sync)
                if not sync:
                    # The beat would take the reset setup as due at once;
                    # the first run waits one interval, or for Sync now. A
                    # rate-limit wait that reaches further is kept.
                    conn.refresh_from_db()
                    wait = timezone.now() + timedelta(minutes=max(conn.poll_interval_minutes, 5))
                    ServiceNowConnection.objects.filter(pk=conn.pk).update(
                        retry_at=Greatest("retry_at", Value(wait, DateTimeField())))
            conn.refresh_from_db()
            queued = (opts.validated_data["sync"] and not skip_reason(conn)
                      and enqueue(conn.pk, full=True))
            return Response({**setup_payload(conn), "queued": bool(queued)})
        return Response(setup_payload(conn))

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def fields(self, request, pk=None):
        """The columns of the ``?table=`` tables that can go into custom
        fields, each with a guessed type and the field it most likely goes
        into, and the custom fields there are."""
        conn = self.get_object()
        tables = list(dict.fromkeys(request.query_params.getlist("table")))
        if not tables or len(tables) > MAX_TABLES or any(
            not valid_table(t) or not t.startswith(("cmdb_ci_", "u_", "x_")) for t in tables
        ):
            raise serializers.ValidationError({"table": "Give the CI tables to import."})
        reads, unreadable = [], []
        try:
            with ServiceNowClient(conn) as client:
                for table in tables:
                    try:
                        reads.append(list_columns(client, table))
                    except ServiceNowError as exc:
                        if exc.code not in UNREADABLE:
                            raise
                        unreadable.append(table)
        except ServiceNowError as exc:
            return _remote_error(exc)
        fields = list(visible_fields(request, conn.tenant).order_by("label"))
        maps = {m.column: m for m in conn.column_maps.select_related("custom_field")}
        return Response({
            "definitions_read": bool(reads) and all(r["definitions_read"] for r in reads),
            "unreadable": unreadable,
            "columns": custom.suggestions(reads, fields, maps),
            "custom_fields": [custom.field_row(cf) for cf in fields],
            "types": [{"value": t, "label": dict(CUSTOM_FIELD_TYPES)[t]}
                      for t in custom.TYPES],
        })

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="asset-categories")
    def asset_categories(self, request, pk=None):
        """The model categories hardware assets are picked by, each ticked
        when its CI class is one of the ``?table=`` tables."""
        conn = self.get_object()
        tables = [t for t in request.query_params.getlist("table") if valid_table(t)]
        try:
            with ServiceNowClient(conn) as client:
                return Response(assets_.read_categories(client, tables[:MAX_TABLES]))
        except ServiceNowError as exc:
            if exc.code in UNREADABLE:
                return Response({"readable": False, "assets_readable": False,
                                 "categories": []})
            return _remote_error(exc)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def locations(self, request, pk=None):
        """ServiceNow's locations as a tree, each with the site it most likely
        is - same name, else same code, among the sites the reader may see -
        and, with ``?table=``, how many records of those tables are in it."""
        conn = self.get_object()
        tables = list(dict.fromkeys(request.query_params.getlist("table")))
        if len(tables) > MAX_TABLES or any(
            not valid_table(t) or not t.startswith(("cmdb_ci_", "u_", "x_")) for t in tables
        ):
            raise serializers.ValidationError({"table": "Give the CI tables to import."})
        counts, counted, note = {}, False, ""
        try:
            with ServiceNowClient(conn) as client:
                tree = LocationTree.read(client)
                if tables:
                    try:
                        counts, counted = count_locations(client, tables)
                    except ServiceNowError as exc:
                        if exc.code != "rate_limited":
                            raise
                        # The tree is read: the step goes on without counts.
                        counts, note = {}, "Request limit reached: not counted"
        except ServiceNowError as exc:
            return _remote_error(exc)
        sites = rbac.restrict_queryset(
            Site.objects.filter(tenant=conn.tenant), request.user, conn.tenant, "site", "view")
        by_name, by_code = {}, {}
        for pk_, name, code in sites.order_by("name").values_list("id", "name", "code"):
            site = {"id": str(pk_), "name": name}
            by_name.setdefault(name.casefold(), site)
            if code:
                by_code.setdefault(code.casefold(), site)
        rows = []
        for s, n in tree.nodes.items():
            if not n["name"]:
                continue
            key = n["name"].casefold()
            match, how = by_name.get(key), "name"
            if match is None:
                match, how = by_code.get(key), "code"
            rows.append({
                "sys_id": s, "name": n["name"], "path": tree.path(s), "parent": n["parent"],
                "depth": len(tree.chain(s)) - 1, "match": match,
                "match_by": how if match else "", "records": counts.get(s, 0),
            })
        rows.sort(key=lambda r: r["path"].casefold())
        named = len(rows)
        if len(rows) > MAX_PLACES:
            # The ones with records first, so a cut never hides them.
            rows = sorted(rows, key=lambda r: -r["records"])[:MAX_PLACES]
            rows.sort(key=lambda r: r["path"].casefold())
        return Response({
            "locations": rows,
            "truncated": tree.truncated or named > MAX_PLACES,
            "counted": bool(tables) and not note,
            "counts_complete": counted,
            "note": note,
        })

    @extend_schema(responses=OpenApiTypes.OBJECT, request=ImportSetupSerializer)
    @action(detail=True, methods=["post"])
    def preview(self, request, pk=None):
        """What a first run with this setup would propose. Writes nothing."""
        conn = self.get_object()
        ser = ImportSetupSerializer(
            data=request.data, context={"request": request, "tenant": conn.tenant})
        ser.is_valid(raise_exception=True)
        return _preview(conn, ser.config(), request)

    @extend_schema(responses=OpenApiTypes.OBJECT, request=None)
    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Queue a full run now. ``queued`` is false when one is under way."""
        conn = self.get_object()
        why = {
            "gone-or-disabled": "The connection is disabled.",
            "not-set-up": "Finish the import setup first.",
        }.get(skip_reason(conn), "")
        if why:
            return Response({"detail": why}, status=400)
        # A run asked for by hand does not wait: clearing the wait also lets a
        # scheduled job already in the queue run instead of skipping.
        ServiceNowConnection.objects.filter(pk=conn.pk).update(retry_at=None)
        return Response({"queued": enqueue(conn.pk, full=True),
                         "waits": going(conn.pk) is not None}, status=202)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def runs(self, request, pk=None):
        """The connection's recent runs, newest first. The records a run could
        not match are listed for those who may see the review list."""
        conn = self.get_object()
        names = rbac.has_unscoped_action(
            request.user, conn.tenant, "servicenowchange", "view")
        runs = list(conn.runs.order_by("-started_at")[:runs_.KEEP])
        visible = _visible_made(request, conn.tenant, runs)
        return Response({"results": [
            runs_.row(r, unmatched=names, visible=visible) for r in runs
        ]})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def models(self, request, pk=None):
        """Models the last full run found no device type for, less those that
        have one by now."""
        conn = self.get_object()
        types = TypeIndex(conn.tenant)
        return Response({"results": [
            m for m in conn.unmatched_models
            if not types.match(m.get("manufacturer") or "", [m.get("model") or ""])
        ]})


#: What a run made, per kind: the model and its permission slug.
_MADE_MODELS = {"sites": (Site, "site"), "tags": (Tag, "tag"),
                "custom_fields": (CustomField, "customfield")}


def _visible_made(request, tenant, runs) -> dict:
    """Per kind, the ids of what the runs made that the reader may see."""
    out = {}
    for kind, (model, slug) in _MADE_MODELS.items():
        ids = {r["id"] for run in runs for r in run.made.get(kind, []) if r.get("id")}
        if not ids:
            continue
        rows = rbac.restrict_queryset(
            model.objects.filter(tenant=tenant, pk__in=ids), request.user, tenant, slug, "view")
        out[kind] = {str(pk) for pk in rows.values_list("pk", flat=True)}
    return out


def _preview(conn, config: ImportConfig, request) -> Response:
    scans: dict = {}
    rows: list = []
    stopped = False
    #: New records that would wait in review for want of a site.
    no_site: set = set()
    try:
        with ServiceNowClient(conn, budget=PREVIEW_BUDGET) as client:
            planner = Planner(conn, config, client)
            try:
                for _table, outcomes in planner.read(scans):
                    for o in outcomes:
                        if o.kind != "same" and len(rows) < PREVIEW_ROWS:
                            rows.append(o)
                        if o.kind == "new" and not o.site_id and not o.detail.get("waits_for"):
                            no_site.add(o.record.sys_id)
                    for o in rows:
                        if o.kind in ("link", "new") and o.record.sys_id in planner.contested:
                            planner.counts[o.kind] -= 1
                            planner.contest(o, planner.contested[o.record.sys_id])
                            planner.counts["ambiguous"] += 1
                    planner.contested.clear()
            except ServiceNowError as exc:
                # A large inventory runs out of time: show what was read.
                if exc.code != "timeout" or not planner.counts["read"]:
                    raise
                stopped = True
    except ServiceNowError as exc:
        return _remote_error(exc)
    devices = dict(rbac.restrict_queryset(
        Device.objects.filter(tenant=conn.tenant, pk__in=[o.device_id for o in rows
                                                          if o.device_id]),
        request.user, conn.tenant, "device", "view",
    ).values_list("id", "name"))
    return Response({
        "counts": {k: planner.counts[k] for k in
                   ("read", "new", "link", "update", "ambiguous", "same", "skipped")},
        "sites": sum(1 for p in config.places.values() if p.create and not p.site_id),
        "no_site": len(no_site - {o.record.sys_id for o in rows if o.kind == "ambiguous"}),
        "total": sum(s.total or 0 for s in scans.values()),
        "hidden": sum(s.hidden for s in scans.values()),
        "stopped": stopped,
        "truncated": len(rows) >= PREVIEW_ROWS,
        "unmatched_models": planner.unmatched_models(),
        "custom_fields": custom.plan_rows(
            config.columns, planner.tags.counts if planner.tags else None),
        "may_add_tags": rbac.has_action(request.user, conn.tenant, "tag", "add"),
        "new_choices": {
            spec.field.label: sorted(planner.new_choices[spec.column])[:custom.MAX_NEW_CHOICES]
            for spec in config.columns if planner.new_choices.get(spec.column)
        },
        "rows": [_preview_row(o, planner, devices) for o in rows],
    })


def _preview_row(o, planner, devices) -> dict:
    values = o.detail.get("values") or {}
    visible = o.device_id in devices
    return {
        "sys_id": o.record.sys_id, "name": o.record.name, "kind": o.kind,
        "table": o.record.table,
        "reason": o.reason or o.detail.get("reason") or "",
        "notes": o.detail.get("notes") or [],
        "device": {"id": str(o.device_id), "name": devices[o.device_id]} if visible else None,
        "site": (values.get("site") or {}).get("label") or o.detail.get("waits_for_name") or "",
        "device_type": (values.get("device_type") or {}).get("label", ""),
        "model": o.record.model_name,
        "fields": [e["label"] for e in o.detail.get("entries") or []] if visible else [],
        # ServiceNow's values; a new device gets them as they are.
        "custom": [
            {"label": v.get("field") or k.partition(":")[2], "value": v["label"]}
            for k, v in values.items() if k.startswith((CF_PREFIX, TAG_PREFIX))
        ] if o.kind == "new" else [],
        "asset": _asset_shown(o.detail.get("asset"), o.device_id is None or visible),
    }


def _asset_shown(asset, visible: bool) -> dict | None:
    """What an asset row will do. Its sentence may name a device, so it goes
    with the device."""
    if not asset:
        return None
    return {"action": asset["action"], "label": asset["label"],
            "summary": asset["summary"] if visible else ""}


# ─── Review list ─────────────────────────────────────────────────────────────


class ServiceNowChangeSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    device = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    url = serializers.SerializerMethodField()
    info = serializers.SerializerMethodField()
    notes = serializers.SerializerMethodField()
    reason = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    matched_by = serializers.SerializerMethodField()
    waits_for = serializers.SerializerMethodField()
    missing_since = serializers.SerializerMethodField()
    values = serializers.SerializerMethodField()
    entries = serializers.SerializerMethodField()
    candidates = serializers.SerializerMethodField()
    version = serializers.SerializerMethodField()
    asset = serializers.SerializerMethodField()

    def get_asset(self, obj) -> dict | None:
        """What an asset row does: ``action``, ``label``, ``summary``,
        ``status``, ``from``, ``fills``, ``item``, ``location``."""
        return obj.detail.get("asset")

    def get_device(self, obj) -> dict | None:
        return {"id": str(obj.device_id), "name": obj.device.name} if obj.device_id else None

    def get_site(self, obj) -> dict | None:
        return {"id": str(obj.site_id), "name": obj.site.name} if obj.site_id else None

    def get_url(self, obj) -> str:
        return record_url(obj.connection.instance, obj.table, obj.sys_id)

    def get_info(self, obj) -> dict:
        return obj.detail.get("info") or {}

    def get_notes(self, obj) -> list[str]:
        return obj.detail.get("notes") or []

    def get_reason(self, obj) -> str:
        return obj.detail.get("reason") or ""

    def get_role(self, obj) -> dict | None:
        return obj.detail.get("role")

    def get_matched_by(self, obj) -> str:
        return dict(ServiceNowLink.MATCH_CHOICES).get(obj.detail.get("matched_by"), "")

    def get_waits_for(self, obj) -> str:
        return "" if obj.site_id else obj.detail.get("waits_for_name") or ""

    def get_missing_since(self, obj) -> str | None:
        return obj.detail.get("since")

    def get_values(self, obj) -> dict:
        return obj.detail.get("values") or {}

    def get_entries(self, obj) -> list[dict]:
        return obj.detail.get("entries") or []

    def get_candidates(self, obj) -> list[dict]:
        seen = self.context.get("candidates") or {}
        return [{"id": c, "name": seen[c]} for c in obj.detail.get("candidates") or []
                if c in seen]

    def get_version(self, obj) -> str:
        return apply_.shown_version(obj)

    class Meta:
        model = ServiceNowChange
        fields = ["id", "connection", "kind", "kind_display", "name", "table", "sys_id", "url",
                  "device", "site", "info", "notes", "reason", "role", "matched_by", "waits_for",
                  "missing_since", "values", "entries", "candidates", "version", "asset",
                  "needs_choice",
                  "ignored", "error", "created_at", "updated_at"]
        read_only_fields = fields


class _AcceptSerializer(serializers.Serializer):
    version = serializers.CharField(max_length=64)
    choices = serializers.DictField(
        child=serializers.ChoiceField(choices=[apply_.DANBYTE, apply_.SERVICENOW]),
        required=False)
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), required=False, allow_null=True)
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=DeviceRole.objects.all(), required=False, allow_null=True)
    device_type_id = TenantScopedPrimaryKeyRelatedField(
        source="device_type", queryset=DeviceType.objects.all(), required=False,
        allow_null=True)


class _PickSerializer(serializers.Serializer):
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all())


class _IdsSerializer(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=False, max_length=MAX_BULK)


def _visible_devices(request, tenant):
    return rbac.restrict_queryset(
        Device.objects.filter(tenant=tenant), request.user, tenant, "device", "view")


class ServiceNowChangeViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """The review list: accept, ignore, restore. Rows come from a run."""

    integration_keys = ("servicenow",)
    http_method_names = ["get", "post", "head", "options"]
    queryset = ServiceNowChange.objects.select_related(
        "connection", "device", "site").order_by("kind", "name", "id")
    serializer_class = ServiceNowChangeSerializer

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
        if params.get("connection"):
            qs = qs.filter(connection_id=_uuid(params["connection"], "connection"))
        if params.get("device"):
            qs = qs.filter(device_id=_uuid(params["device"], "device"))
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
        return {
            str(pk): name for pk, name in _visible_devices(
                self.request, self._tenant_or_403()).filter(pk__in=ids).values_list("id", "name")
        }

    def list(self, request, *args, **kwargs):
        rows = self.paginate_queryset(self.filter_queryset(self.get_queryset()))
        ser = self.get_serializer(
            rows, many=True, context={**self.get_serializer_context(),
                                      "candidates": self._named(rows)})
        return self.get_paginated_response(ser.data)

    def _one(self, change) -> dict:
        """The row with both sides as they are at this moment."""
        if change.table != assets_.ASSET_TABLE and change.kind in (
            ServiceNowChange.LINK, ServiceNowChange.UPDATE
        ):
            entries = apply_.live_entries(change, apply_.rules_of(change.connection))
            change.detail = {**change.detail, "entries": entries}
            change.needs_choice = apply_.needs_choice(entries)
        return self.get_serializer(change, context={
            **self.get_serializer_context(), "candidates": self._named([change])}).data

    def retrieve(self, request, *args, **kwargs):
        return Response(self._one(self.get_object()))

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def counts(self, request):
        """Open rows per kind, and how many are ignored."""
        out = {k: 0 for k, _ in ServiceNowChange.KIND_CHOICES}
        ignored = 0
        for kind, quiet in self.get_queryset().order_by().values_list("kind", "ignored"):
            if quiet:
                ignored += 1
            else:
                out[kind] += 1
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
                 for k in ("site", "role", "device_type") if k in data}
        try:
            detail = apply_.accept(
                change.pk, tenant=self._tenant_or_403(), user=request.user, request=request,
                shown=data["version"], choices=data.get("choices"), picks=picks)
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
        """Say which device the record is. Answers the row to compare; nothing
        changes until it is accepted."""
        change = self.get_object()
        ser = _PickSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        tenant = self._tenant_or_403()
        device = _visible_devices(request, tenant).filter(
            pk=ser.validated_data["device"].pk).first()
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
        return sorted(rows, key=lambda c: (c.kind != ServiceNowChange.SITE, c.name))

    @extend_schema(request=_IdsSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="accept-selected")
    def accept_selected(self, request):
        """Accept up to 100 rows, each on its own. Rows that need a choice are
        left alone and counted in ``needs_choice``.

        With ``background`` up to 10,000 rows of one connection: more than 10
        go to a background run (``202`` with ``run``), and ``409`` when the
        connection has one already."""
        handed = hand_over(request, SERVICENOW, self.get_queryset())
        if handed is not None:
            return handed
        tenant = self._tenant_or_403()
        out = {"accepted": 0, "needs_choice": 0, "failed": []}
        for change in self._selected(request):
            try:
                if change.needs_choice:
                    raise apply_.NeedsChoice("")
                apply_.accept(change.pk, tenant=tenant, user=request.user, request=request)
                out["accepted"] += 1
            except apply_.NeedsChoice:
                out["needs_choice"] += 1
            except apply_.Gone:
                continue  # somebody else was quicker
            except apply_.Refused as exc:
                ServiceNowChange.objects.filter(pk=change.pk).update(error=str(exc)[:500])
                out["failed"].append(
                    {"id": str(change.pk), "name": change.name, "detail": str(exc)})
        return Response(out)

    @extend_schema(request=_IdsSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="ignore-selected")
    def ignore_selected(self, request):
        """Ignore up to 100 rows until ServiceNow's value changes."""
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


def _uuid(value, name):
    import uuid

    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise serializers.ValidationError({name: "Not a valid id."}) from None


# ─── Linked records ──────────────────────────────────────────────────────────


class ServiceNowLinkSerializer(serializers.ModelSerializer):
    connection_name = serializers.CharField(source="connection.name", read_only=True)
    device = serializers.SerializerMethodField()
    matched_by_display = serializers.CharField(source="get_matched_by_display", read_only=True)
    url = serializers.SerializerMethodField()
    last_sync_at = serializers.DateTimeField(source="connection.last_sync_at", read_only=True)

    def get_device(self, obj) -> dict | None:
        return {"id": str(obj.device_id), "name": obj.device.name} if obj.device_id else None

    def get_url(self, obj) -> str:
        return record_url(obj.connection.instance, obj.table, obj.sys_id)

    class Meta:
        model = ServiceNowLink
        fields = ["id", "connection", "connection_name", "sys_id", "table", "name", "url",
                  "device", "matched_by", "matched_by_display", "last_seen_at",
                  "missing_since", "last_sync_at", "created_at"]
        read_only_fields = fields


class ServiceNowLinkViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Which device each ServiceNow record is. Deleting a link leaves both
    sides as they are."""

    integration_keys = ("servicenow",)
    http_method_names = ["get", "delete", "head", "options"]
    queryset = ServiceNowLink.objects.select_related("connection", "device").order_by(
        "name", "id")
    serializer_class = ServiceNowLinkSerializer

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
        ServiceNowChange.objects.filter(
            connection_id=instance.connection_id, sys_id=instance.sys_id).delete()
        instance.delete()
