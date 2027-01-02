"""``/api/cable-managers/``: the cable managers of every rack in one list
(docs/dcim/racks.md → Cable managers).

A row is a ``RackPathway`` that is a horizontal or vertical manager: one of a
rack's own, one its rack type gives it, or one of its kit's that someone added
or cables run through. It is read here and written through
``/api/rack-pathways/``."""
from __future__ import annotations

from django.db.models import Case, CharField, Exists, F, OuterRef, Q, Value, When
from django.db.models.functions import Cast, Concat
from rest_framework import serializers

from . import list_specs
from . import rack_pathways as rp
from .cable_ways import loads_of
from .list_table import TableListMixin
from .models import Cable, CableWay, Rack, RackPathway, RackType
from .views import _get_active_tenant
from .viewsets import TenantScopedReadViewSet

MANAGERS = ("horizontal", "vertical")


def managers(qs):
    """The rows of ``qs`` that are cable managers and not hidden, with
    ``manager_kind``. A plain channel between the posts of a rack without a
    kit counts once it has a model."""
    from_type = RackPathway.objects.filter(
        rack_type=OuterRef("rack__rack_type"), key="", kind__in=MANAGERS,
    ).annotate(ref=Concat(Value("type:"), Cast("pk", CharField()))).filter(ref=OuterRef("key"))
    in_kit = Q(key__startswith="path:vertical:") & (
        Q(accessory_type__isnull=False) | Q(rack__kit__isnull=False)
        | Q(rack__rack_type__kit__isnull=False) | Q(rack_type__kit__isnull=False))
    return (
        qs.exclude(hidden=True)
        .annotate(_typed=Exists(from_type))
        .filter(Q(key="", kind__in=MANAGERS) | in_kit | Q(_typed=True))
        .annotate(manager_kind=Case(
            When(~Q(kind=""), then=F("kind")),
            When(key__startswith="path:vertical:", then=Value("vertical")),
            default=Value("horizontal"), output_field=CharField()))
    )


class _Ref(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()


class CableManagerSerializer(serializers.Serializer):
    """One cable manager as its rack has it."""

    id = serializers.UUIDField(help_text="Its row in /api/rack-pathways/.")
    key = serializers.CharField(help_text="Its key among the pathways of its rack.")
    name = serializers.CharField()
    rack = _Ref(allow_null=True)
    rack_type = _Ref(allow_null=True, help_text="Set when every rack of this type has it.")
    site = _Ref(allow_null=True)
    kind = serializers.ChoiceField(choices=MANAGERS)
    subkind = serializers.CharField()
    side = serializers.CharField()
    face = serializers.CharField()
    u_from = serializers.IntegerField(allow_null=True)
    u_to = serializers.IntegerField(allow_null=True)
    accessory_type = _Ref(allow_null=True)
    cables = serializers.IntegerField(
        allow_null=True, help_text="Null on a rack type, and without view on cable routes.")
    full_pct = serializers.IntegerField(
        allow_null=True, help_text="How full it is, in percent of its fill limit.")


def _ref(obj):
    return {"id": obj.pk, "name": str(obj.name)} if obj is not None else None


class CableManagerViewSet(TableListMixin, TenantScopedReadViewSet):
    """The cable managers of all racks. Filters: ``rack``, ``accessory_type``
    and ``search`` (rack, model or name)."""

    queryset = RackPathway.objects.select_related(
        "rack__site", "rack__kit", "rack__rack_type__kit", "rack_type__kit",
        "accessory_type", "device__device_type",
    ).order_by("rack__name", "rack_type__name", "u_from", "pk")
    serializer_class = CableManagerSerializer
    table_spec = list_specs.CABLE_MANAGER_TABLE

    def _may(self, model, name):
        from auth_api import rbac

        tenant = _get_active_tenant(self.request)
        return rbac.restrict_queryset(
            model.objects.filter(tenant=tenant), self.request.user, tenant, name, "view")

    def get_queryset(self):
        from .topology_views import _uuid_param

        qs = super().get_queryset()
        if _get_active_tenant(self.request) is None:
            return qs
        qs = managers(qs).filter(
            Q(rack__in=self._may(Rack, "rack").values("pk"))
            | Q(rack_type__in=self._may(RackType, "racktype").values("pk")))
        p = self.request.query_params
        for name in ("rack", "accessory_type"):
            value = _uuid_param(p, name)
            if value:
                qs = qs.filter(**{f"{name}_id": value})
        if s := p.get("search", "").strip():
            qs = qs.filter(
                Q(name__icontains=s) | Q(rack__name__icontains=s)
                | Q(rack_type__name__icontains=s) | Q(accessory_type__name__icontains=s)
                | Q(description__icontains=s))
        return qs

    def get_serializer(self, *args, **kwargs):
        if kwargs.get("many") and args:
            args = (self._docs(list(args[0])), *args[1:])
        elif args and isinstance(args[0], RackPathway):
            args = (self._docs([args[0]])[0], *args[1:])
        return super().get_serializer(*args, **kwargs)

    def _docs(self, rows) -> list[dict]:
        """The rows as their racks resolve them: one pass over the pathways
        of the racks and rack types they are on."""
        tenant = _get_active_tenant(self.request)
        racks = {r.rack_id: r.rack for r in rows if r.rack_id}
        types = {r.rack_type_id: r.rack_type for r in rows if r.rack_type_id}
        type_ids = {r.rack_type_id for r in racks.values() if r.rack_type_id} | set(types)
        by_rack: dict = {}
        by_type: dict = {}
        readable = TenantScopedReadViewSet.get_queryset(self)
        for row in rp.rows_of(readable.filter(Q(rack__in=racks) | Q(rack_type__in=type_ids))):
            if row.rack_id:
                by_rack.setdefault(row.rack_id, []).append(row)
            else:
                by_type.setdefault(row.rack_type_id, []).append(row)
        ways = self._ways(tenant, racks)
        found: dict[str, tuple[dict, dict | None]] = {}
        for pk, rack in racks.items():
            items = rp.resolve_rack(rack, rows=by_rack.get(pk, []),
                                    type_rows=by_type.get(rack.rack_type_id, []))
            loads = None if ways is None else loads_of(items, ways.get(pk, []))
            for it in items:
                if it["id"]:
                    found[it["id"]] = (it, None if loads is None else loads.get(it["id"]))
        for pk, rack_type in types.items():
            for it in rp.resolve_type(rack_type, rows=by_type.get(pk, [])):
                if it["id"]:
                    found[it["id"]] = (it, None)
        out = []
        for row in rows:
            it, load = found[str(row.pk)]
            out.append({
                **{f: it[f] for f in ("id", "key", "kind", "subkind", "side", "face",
                                      "u_from", "u_to")},
                "name": it["label"],
                "rack": _ref(row.rack) if row.rack_id else None,
                "rack_type": _ref(row.rack_type) if row.rack_type_id else None,
                "site": _ref(row.rack.site) if row.rack_id else None,
                "accessory_type": _ref(it["accessory_type"]),
                "cables": load["cables"] if load else None,
                "full_pct": load["full_pct"] if load else None,
            })
        return out

    def _ways(self, tenant, racks) -> dict | None:
        """``{rack id: its recorded cable routes}``, of the cables the reader
        may view; None without view on cable routes."""
        from auth_api import rbac

        from .cable_scope import restrict_cables

        user = self.request.user
        if not rbac.has_action(user, tenant, "cableway", "view"):
            return None
        ways = rbac.restrict_queryset(
            CableWay.objects.filter(tenant=tenant, rack__in=racks, state="recorded"),
            user, tenant, "cableway", "view")
        cables = restrict_cables(
            Cable.objects.filter(tenant=tenant, pk__in=ways.values("cable_id")),
            user, tenant, "view")
        out: dict = {}
        for way in ways.filter(cable__in=cables.values("pk")).select_related("cable__cable_type"):
            out.setdefault(way.rack_id, []).append(way)
        return out

