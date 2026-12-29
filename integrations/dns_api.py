"""DNS API for the zones of Windows servers, of Azure and of Danbyte itself:
zones (read + per-zone sync opt-in), drift review, and a live zone-record viewer
(fetched from the server or Azure on demand, not stored). Azure is only read."""
from __future__ import annotations

import re

from django.db import transaction
from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from api.bulk_edit import BulkEditMixin, BulkEditSpec
from api.models import IPAddress
from api.serializers import (
    NumIdModelSerializer,
    StatusMiniSerializer,
    TenantScopedModelSerializer,
)
from api.viewsets import TenantScopedViewSet

from .models import DnsDrift, DnsRecord, DnsZone
from .toggles import IntegrationToggleMixin, integration_enabled
from .virt_client import VirtAPIError
from .winrm_client import WinRMError, ps_str, rows_of, run_json


def _slim(*prefix: str) -> list[str]:
    """What no list needs of the Azure source it joins, the login first."""
    return ["__".join((*prefix, "source", f)) for f in (
        "credentials", "diagnostics", "last_sync_log", "last_sync_error", "last_sync_skipped")]


class DnsZoneSerializer(serializers.ModelSerializer):
    connection_name = serializers.SerializerMethodField()

    def get_connection_name(self, obj) -> str:
        # "" = a local (Danbyte-authored) zone with no server behind it.
        return obj.connection.name if obj.connection_id else ""
    drift_count = serializers.IntegerField(read_only=True)
    #: The Azure source, "" for any other zone.
    source_name = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField(
        help_text='Of an Azure zone: "read", "gone" from Azure, or "off", no longer read.')
    resource_group = serializers.SerializerMethodField(
        help_text='Of an Azure zone, in lowercase. "" for any other.')
    networks = serializers.SerializerMethodField(
        help_text="The virtual networks an Azure private zone is linked to. Only for one zone.")

    def get_source_name(self, obj) -> str:
        return obj.source.name if obj.source_id else ""

    def get_state(self, obj) -> str:
        return obj.azure_state

    def get_resource_group(self, obj) -> str:
        # Two groups can each have a zone of the same name.
        parts = obj.ext_id.split("/")
        return parts[4] if obj.source_id and len(parts) > 4 else ""

    def get_networks(self, obj) -> list[dict]:
        request = self.context.get("request")
        if request is None or not isinstance(self.instance, DnsZone):
            return []
        from .azure_dns import linked_networks

        return linked_networks(obj, request.user) if obj.source_id else []

    class Meta:
        model = DnsZone
        fields = ["id", "connection", "connection_name", "name", "zone_type",
                  "is_reverse", "sync", "auto_create", "managed", "record_count",
                  "drift_count", "last_seen_at", "updated_at",
                  "source", "source_name", "state", "resource_group", "networks",
                  "missing_since"]
        read_only_fields = [f for f in fields
                            if f not in ("sync", "auto_create")]


class DnsZoneWriteSerializer(TenantScopedModelSerializer):
    """Author a zone in Danbyte. DNS is Danbyte-authoritative for managed
    content (pushing to a DNS backend is a later phase), so this stores the zone
    locally - it is not created on the server."""

    class Meta:
        model = DnsZone
        fields = ["id", "connection", "name", "is_reverse", "sync", "auto_create"]

    def validate_name(self, value):
        name = (value or "").strip().rstrip(".").lower()
        if not name:
            raise serializers.ValidationError("Enter a zone name, e.g. lab.example.com.")
        # A slash is for a reverse zone of part of a /24: 0/25.2.0.192.in-addr.arpa.
        if not re.fullmatch(r"[\w./-]+", name):
            raise serializers.ValidationError(
                "A zone name has letters, digits, dots, dashes and underscores.")
        return name


#: Why a synced zone stays, for the single and the bulk delete alike.
MIRRORED_ZONE = ("Only zones authored in Danbyte can be deleted; this one is "
                 "mirrored from the server.")
READ_ZONE = "This zone is still read from Azure. It would come back with the next sync."


def _why_kept(zone) -> str | None:
    """Why ``zone`` can't be deleted, or None. One that Azure no longer has, or
    that is no longer read, is for a person to clear away."""
    if zone.source_id:
        return READ_ZONE if zone.azure_state == "read" else None
    return None if zone.managed else MIRRORED_ZONE


class DnsZoneViewSet(BulkEditMixin, IntegrationToggleMixin, TenantScopedViewSet):
    """Zones are read from sync; the per-zone ``sync`` / ``auto_create`` opt-ins
    are PATCHable. A zone can also be **authored** here (POST) - stored as a
    Danbyte-owned ``managed`` zone that sync never prunes - and a managed zone
    can be removed (DELETE). Synced zones can't be deleted (sync would recreate
    them); the bulk delete keeps them with the same reason."""

    bulk_edit = BulkEditSpec(fields=("sync", "auto_create"), tags=False)

    # No integration gate: zones are a first-class IPAM feature. The DNS
    # toggle only governs the Windows-sync machinery (connections, drift).
    tenant_field = "connection__tenant"
    http_method_names = ["get", "post", "patch", "delete"]
    queryset = DnsZone.objects.select_related("connection", "source").defer(
        *_slim()).order_by("name")
    serializer_class = DnsZoneSerializer
    rbac_action_map = {**BulkEditMixin.rbac_action_map, "records": "view"}

    def get_serializer_class(self):
        if self.action == "create":
            return DnsZoneWriteSerializer
        return DnsZoneSerializer

    def _conn_in_tenant(self, conn):
        tenant = self._tenant_or_403()
        if conn is None or conn.tenant_id != tenant.id:
            raise ValidationError({"connection": "Unknown server connection."})
        return conn

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        conn = serializer.validated_data.get("connection")
        if conn is not None:
            self._conn_in_tenant(conn)
        name = serializer.validated_data["name"]
        clash = (
            DnsZone.objects.filter(connection=conn, name=name)
            if conn is not None
            else DnsZone.objects.filter(
                connection__isnull=True, source__isnull=True, tenant=tenant, name=name
            )
        )
        if clash.exists():
            raise ValidationError(
                {"name": "A zone with that name already exists "
                         + ("on that server." if conn else "here.")}
            )
        # A local zone carries the tenant itself; a server zone rides its
        # connection's.
        serializer.save(managed=True, tenant=None if conn else tenant)

    def perform_destroy(self, instance):
        if why := _why_kept(instance):
            raise ValidationError({"detail": why})
        instance.delete()

    def bulk_blocker(self, obj) -> str | None:
        return _why_kept(obj)

    def get_queryset(self):
        from django.db.models import Count

        from api.views import _get_active_tenant
        from auth_api.drf import restrict_for_view

        # Bimodal tenant scope (like DhcpScope): synced zones ride their
        # connection's tenant, local and Azure zones carry tenant directly.
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = restrict_for_view(
            self,
            self.queryset.filter(
                Q(connection__tenant=tenant)
                | Q(connection__isnull=True, tenant=tenant)
            ),
        ).annotate(drift_count=Count("drifts"))
        conn = self.request.query_params.get("connection")
        if conn:
            qs = qs.filter(connection_id=conn)
        source = self.request.query_params.get("source")
        if source:
            qs = qs.filter(source_id=source)
        s = (self.request.query_params.get("search") or "").strip()
        if s:
            qs = qs.filter(name__icontains=s)
        return qs

    @action(detail=True, methods=["get"])
    def records(self, request, pk=None):
        """The zone's records, straight off the server or from Azure (capped
        at 500)."""
        zone = self.get_object()
        if zone.source_id:
            from .azure_dns import live

            try:
                return Response({"ok": True, **live(zone)})
            except VirtAPIError as exc:
                return Response({"ok": False, "error": str(exc)}, status=502)
        if zone.connection is None:
            raise ValidationError(
                {"detail": "This zone is kept in Danbyte and has no server to ask."}
            )
        script = f"""
@(Get-DnsServerResourceRecord -ZoneName {ps_str(zone.name)} -ErrorAction Stop |
  Select-Object -First 500 HostName, @{{n='rtype';e={{[string]$_.RecordType}}}},
    @{{n='ttl';e={{$_.TimeToLive.ToString()}}}},
    @{{n='data';e={{
      if ($_.RecordType -eq 'A') {{ $_.RecordData.IPv4Address.IPAddressToString }}
      elseif ($_.RecordType -eq 'AAAA') {{ $_.RecordData.IPv6Address.IPAddressToString }}
      elseif ($_.RecordType -eq 'PTR') {{ $_.RecordData.PtrDomainName }}
      elseif ($_.RecordType -eq 'CNAME') {{ $_.RecordData.HostNameAlias }}
      elseif ($_.RecordType -eq 'NS') {{ $_.RecordData.NameServer }}
      elseif ($_.RecordType -eq 'MX') {{ $_.RecordData.MailExchange }}
      elseif ($_.RecordType -eq 'TXT') {{ $_.RecordData.DescriptiveText }}
      elseif ($_.RecordType -eq 'SOA') {{ $_.RecordData.PrimaryServer }}
      else {{ '' }}
    }}}}) | ConvertTo-Json -Depth 4
"""
        try:
            rows = rows_of(run_json(zone.connection, script))
        except WinRMError as exc:
            return Response({"ok": False, "error": str(exc)}, status=502)
        return Response({"ok": True, "records": rows})


class DnsRecordIPSerializer(NumIdModelSerializer):
    """Just enough of the IPAM row for the addresses table on a name page.

    Every field here is reachable through the viewset's ``select_related``, so
    serialising N records costs no extra queries. Adding anything that needs a
    fresh query - tags, custom fields, the interface chain - would turn the
    round-robin table into an N+1, so don't.
    """

    status = StatusMiniSerializer(read_only=True)
    prefix_cidr = serializers.CharField(source="prefix.cidr", read_only=True,
                                        default=None)
    assigned_to = serializers.SerializerMethodField()

    class Meta:
        model = IPAddress
        fields = ["id", "ip_address", "status", "prefix", "prefix_cidr",
                  "assigned_to"]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_assigned_to(self, obj):
        """``{kind, id, name}`` for whatever holds this address, else None."""
        if obj.assigned_device_id:
            return {"kind": "device", "id": str(obj.assigned_device_id),
                    "name": obj.assigned_device.name}
        if obj.assigned_vm_id:
            return {"kind": "vm", "id": str(obj.assigned_vm_id),
                    "name": obj.assigned_vm.name}
        return None


class DnsRecordSerializer(serializers.ModelSerializer):
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    connection = serializers.CharField(source="zone.connection_id", read_only=True)
    connection_name = serializers.CharField(
        source="zone.connection.name", read_only=True
    )
    source = serializers.UUIDField(source="zone.source_id", read_only=True, allow_null=True)
    source_name = serializers.SerializerMethodField()
    ip_detail = DnsRecordIPSerializer(source="ip_address", read_only=True)

    def get_source_name(self, obj) -> str:
        return obj.zone.source.name if obj.zone.source_id else ""

    class Meta:
        model = DnsRecord
        fields = ["id", "zone", "zone_name", "connection", "connection_name",
                  "name", "record_type", "data", "ip", "ip_address", "ip_detail",
                  "ttl", "managed", "last_seen_at", "source", "source_name", "unlinked"]
        read_only_fields = fields


class DnsRecordWriteSerializer(TenantScopedModelSerializer):
    """Create/edit an **authored** (managed) record. Per-type validation mirrors
    what netbox-dns enforces; the record lives in Danbyte as the source of truth
    (pushing to a DNS backend is a later phase)."""

    class Meta:
        model = DnsRecord
        fields = ["id", "zone", "name", "record_type", "data", "ttl"]

    def validate_zone(self, zone):
        tenant = self.context.get("tenant")
        if tenant is not None and zone.connection_id and \
                zone.connection.tenant_id != tenant.id:
            raise serializers.ValidationError("Zone is not in your tenant.")
        if zone.source_id:
            raise serializers.ValidationError(
                "This zone is read from Azure. Add the record there.")
        return zone

    def validate(self, attrs):
        import ipaddress as _ip

        rtype = attrs.get("record_type") or getattr(
            self.instance, "record_type", ""
        )
        data = (attrs.get("data") or getattr(self.instance, "data", "")).strip()
        if not data:
            raise serializers.ValidationError({"data": "Value is required."})

        def bad(msg):
            raise serializers.ValidationError({"data": msg})

        if rtype == "A":
            try:
                if _ip.ip_address(data).version != 4:
                    bad("An A record's value must be an IPv4 address.")
            except ValueError:
                bad("An A record's value must be an IPv4 address.")
        elif rtype == "AAAA":
            try:
                if _ip.ip_address(data).version != 6:
                    bad("An AAAA record's value must be an IPv6 address.")
            except ValueError:
                bad("An AAAA record's value must be an IPv6 address.")
        elif rtype in ("CNAME", "NS", "PTR"):
            if " " in data:
                bad(f"A {rtype} value must be a single hostname.")
        elif rtype == "MX":
            parts = data.split()
            if len(parts) != 2 or not parts[0].isdecimal():
                bad('MX must be "<priority> <mail-host>", e.g. "10 mail.x.com".')
        elif rtype == "SRV":
            parts = data.split()
            if len(parts) != 4 or not all(p.isdecimal() for p in parts[:3]):
                bad('SRV must be "<pri> <weight> <port> <target>".')
        elif rtype == "CAA":
            parts = data.split(maxsplit=2)
            if len(parts) != 3 or not parts[0].isdecimal():
                bad('CAA must be "<flags> <tag> <value>", e.g. "0 issue ca.x".')
        # TXT: any non-empty value is fine.
        return attrs

    def create(self, validated_data):
        validated_data["managed"] = True
        rtype, data = validated_data["record_type"], validated_data["data"]
        if rtype in ("A", "AAAA"):
            validated_data["ip"] = data
        return super().create(validated_data)


class DnsRecordViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Read stored A/AAAA/PTR records from reconciled zones. Filter by
    ``?zone=``, ``?connection=``, ``?source=``, ``?ip=``, ``?ip_address=<id>``,
    ``?prefix=<id>``, ``?type=``, ``?search=``. ``import`` /
    ``import_unmatched`` pull untracked records into IPAM (needs
    ``ipaddress.add``). No integration gate - records in local zones are
    authorable with no Windows server at all."""

    tenant_field = "zone__connection__tenant"
    http_method_names = ["get", "post", "patch", "delete"]
    queryset = DnsRecord.objects.select_related(
        "zone", "zone__connection", "zone__source", "ip_address",
        # Everything DnsRecordIPSerializer reads - see its docstring.
        "ip_address__status", "ip_address__prefix",
        "ip_address__assigned_device", "ip_address__assigned_vm",
    ).defer(*_slim("zone")).order_by("name")
    serializer_class = DnsRecordSerializer
    version_serializer_class = DnsRecordWriteSerializer
    # These POST actions gate on ipaddress.add (checked in the handler), not on
    # a dnsrecord write - so map them to the read action for the type-level gate.
    rbac_action_map = {"import_": "view", "import_unmatched": "view"}

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return DnsRecordWriteSerializer
        return DnsRecordSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["tenant"] = self._tenant_or_403()
        return ctx

    def perform_create(self, serializer):
        # DnsRecord scopes through zone→connection→tenant (a traversal, not an
        # own tenant field), so the base tenant-injection can't apply here - the
        # zone (validated to the tenant) carries it.
        serializer.save()

    def _guard_managed(self):
        """Only authored records are editable; the synced mirror is read-only."""
        if not self.get_object().managed:
            raise PermissionDenied(
                "This record is synced from a DNS server and is read-only. "
                "Only records created in Danbyte can be edited."
            )

    def update(self, request, *args, **kwargs):
        self._guard_managed()
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        self._guard_managed()
        return super().destroy(request, *args, **kwargs)

    def _require_ip_add(self, request):
        from auth_api import rbac

        tenant = self._tenant_or_403()
        if not (
            request.user.is_superuser
            or rbac.has_action(request.user, tenant, "ipaddress", "add")
        ):
            raise PermissionDenied("You can't create IP addresses.")

    def _import(self, request, record):
        """The address of ``record``. In a network from Azure it may be at a
        site this person may not write to."""
        from auth_api import rbac

        from .dns_sync import import_record

        with transaction.atomic():
            row = import_record(record)
            if record.zone.source_id and not rbac.can_act_on(
                    request.user, self._tenant_or_403(), "ipaddress", "add", row):
                raise PermissionDenied("You can't add this IP address.")
        return row

    @action(detail=True, methods=["post"], url_path="import")
    def import_(self, request, pk=None):
        """Create the IPAddress for this record and link it."""
        from .dns_sync import DnsImportError, suggested_prefix_cidr

        self._require_ip_add(request)
        record = self.get_object()
        try:
            ip = self._import(request, record)
        except DnsImportError as exc:
            if exc.reason != "no_prefix":
                return Response(
                    {"ok": False, "error": str(exc), "reason": exc.reason}, status=400)
            # A missing containing prefix is recoverable: tell the client so it
            # can offer to create one (with a suggested CIDR) and retry.
            return Response(
                {"ok": False, "error": str(exc), "reason": "no_prefix",
                 "suggested_prefix": suggested_prefix_cidr(record.ip),
                 **({"vrf_id": exc.vrf_id} if exc.vrf_id else {})},
                status=400,
            )
        return Response({"ok": True, "ip_address": str(ip.id)})

    @action(detail=False, methods=["post"])
    def import_unmatched(self, request, pk=None):
        """Import unlinked records: every one in a zone (``{"zone": "<id>"}``)
        or the ones listed (``{"ids": [...]}``, at most 5000; ids outside the
        tenant or already linked are left out). Returns how many were created
        and how many were skipped (no prefix)."""
        from .dns_sync import DnsImportError

        self._require_ip_add(request)
        data = request.data or {}
        zone_id, ids = data.get("zone"), data.get("ids")
        if ids is not None:
            if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                return Response({"ids": "A list of record ids."}, status=400)
            if len(ids) > 5000:
                return Response({"ids": "At most 5000 at a time."}, status=400)
            import uuid

            try:
                ids = [uuid.UUID(i) for i in ids]
            except ValueError:
                return Response({"ids": "A list of record ids."}, status=400)
            qs = self.get_queryset().filter(id__in=ids)
        elif zone_id:
            qs = self.get_queryset().filter(zone_id=zone_id)
        else:
            return Response({"detail": "zone or ids is required."}, status=400)
        qs = qs.filter(ip_address__isnull=True)
        created, skipped = 0, 0
        for record in qs:
            try:
                self._import(request, record)
                created += 1
            except (DnsImportError, PermissionDenied):
                skipped += 1
        return Response({"ok": True, "created": created, "skipped": skipped})

    def get_queryset(self):
        from api.views import _get_active_tenant
        from auth_api.drf import restrict_for_view

        # Bimodal like the zones: a record in a local or Azure zone scopes by
        # the zone's own tenant.
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = restrict_for_view(
            self,
            self.queryset.filter(
                Q(zone__connection__tenant=tenant)
                | Q(zone__connection__isnull=True, zone__tenant=tenant)
            ),
        )
        p = self.request.query_params
        if p.get("zone"):
            qs = qs.filter(zone_id=p["zone"])
        if p.get("connection"):
            qs = qs.filter(zone__connection_id=p["connection"])
        if p.get("source"):
            qs = qs.filter(zone__source_id=p["source"])
        if p.get("ip"):
            qs = qs.filter(ip=p["ip"])
        if p.get("ip_address"):
            # What the page of an address shows: the records with the address.
            # Of Azure's only those that are this row, and not the same address
            # in another VRF.
            here = IPAddress.objects.filter(tenant=tenant, pk=p["ip_address"]).values("ip_address")
            qs = qs.filter(Q(ip_address_id=p["ip_address"])
                           | Q(ip__in=here, zone__source__isnull=True))
        if p.get("prefix"):
            qs = qs.filter(ip_address__prefix_id=p["prefix"])
        if p.get("type"):
            qs = qs.filter(record_type=p["type"])
        if p.get("name"):
            # Exact, case-insensitive, trailing dot optional: a name page asks
            # for one name, and `search` would also return web01 for web.
            qs = qs.filter(name__iexact=p["name"].strip().rstrip("."))
        s = (p.get("search") or "").strip()
        if s:
            qs = qs.filter(name__icontains=s) | qs.filter(data__icontains=s)
        return qs


class DnsDriftSerializer(serializers.ModelSerializer):
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    kind_display = serializers.SerializerMethodField()

    def get_kind_display(self, obj) -> str:
        if obj.kind == "missing_record" and obj.zone.source_id:
            return "No record in Azure"
        return obj.get_kind_display()

    class Meta:
        model = DnsDrift
        fields = ["id", "zone", "zone_name", "kind", "kind_display",
                  "record_type", "ip", "ip_address", "danbyte_name",
                  "server_name", "last_seen_at"]
        read_only_fields = fields


class DnsDriftViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """What differs between a zone and the DNS names of addresses. That of a
    Windows server is here while DNS sync is on, that of Azure while Azure sync
    is."""

    integration_keys = ("dns", "virt_azure")
    http_method_names = ["get", "post"]
    queryset = DnsDrift.objects.select_related(
        "zone", "zone__connection", "zone__source", "ip_address"
    ).defer(*_slim("zone")).order_by("ip")
    serializer_class = DnsDriftSerializer
    rbac_action_map = {"resolve": "change"}

    def create(self, request, *args, **kwargs):
        from rest_framework.exceptions import MethodNotAllowed

        raise MethodNotAllowed("POST")

    def get_queryset(self):
        from api.views import _get_active_tenant
        from auth_api.drf import restrict_for_view

        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        kept = Q(pk__in=[])
        if integration_enabled(tenant, "dns"):
            kept |= Q(zone__connection__tenant=tenant)
        if integration_enabled(tenant, "virt_azure"):
            kept |= Q(zone__source__tenant=tenant)
        qs = restrict_for_view(self, self.queryset.filter(kept))
        conn = self.request.query_params.get("connection")
        if conn:
            qs = qs.filter(zone__connection_id=conn)
        source = self.request.query_params.get("source")
        if source:
            qs = qs.filter(zone__source_id=source)
        zone = self.request.query_params.get("zone")
        if zone:
            qs = qs.filter(zone_id=zone)
        return qs

    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        """Settle one drift. Body: ``{"strategy": "accept" | "push"}``.

        accept - the server wins: take its name onto the IP (or clear the
        name when the server has no record). push - Danbyte wins: rewrite
        the record on the server to match the IP's DNS name. Azure is only
        read, so there is no push for its zones.
        """
        from .azure_dns import accepted_name
        from .dns_sync import push_record

        drift = self.get_object()
        strategy = (request.data or {}).get("strategy")
        if strategy == "accept":
            row = drift.ip_address
            if drift.zone.source_id:
                from auth_api import rbac

                if not rbac.can_act_on(
                        request.user, self._tenant_or_403(), "ipaddress", "change", row):
                    raise PermissionDenied("You can't change this IP address.")
                row.dns_name = accepted_name(drift)
            else:
                row.dns_name = drift.server_name if drift.kind == "mismatch" else ""
            row.save(update_fields=["dns_name"])
            drift.delete()
        elif strategy == "push" and drift.zone.connection is None:
            return Response(
                {"detail": "Danbyte only reads from Azure. Change the record there."},
                status=400)
        elif strategy == "push":
            try:
                push_record(drift.zone.connection, drift.zone, drift)
            except (WinRMError, ValueError) as exc:
                return Response({"ok": False, "error": str(exc)}, status=502)
            drift.delete()
        else:
            return Response(
                {"detail": "strategy must be 'accept' or 'push'."}, status=400
            )
        return Response({"ok": True})
