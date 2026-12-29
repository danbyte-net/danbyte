"""Routing REST surface. Registered on the api router under ``routing/`` so
bulk edit, planned changes, CSV import/export and the assistant see the
types with no extra wiring."""
from __future__ import annotations

import dataclasses
import json
import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Q
from django.http import HttpResponse
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from api.bulk_edit import BulkEditMixin, BulkEditSpec
from api.cf_search import cf_text_q
from api.filters import apply_tag_filter
from api.natural import natural
from api.views import _get_active_tenant
from api.viewsets import (
    NATURAL_NAME,
    CloneableMixin,
    SecretPSKViewSetMixin,
    StandardPagination,
    TenantScopedViewSet,
)
from api.visible_counts import related_count_expr
from auth_api.drf import restrict_for_view
from auth_api.site_paths import SITE_PATHS, site_in_q
from core.tags import TAGS

from .models import (
    ROA,
    VTEP,
    ASPathList,
    ASPathListRule,
    BFDProfile,
    BGPAddressFamily,
    BGPInstance,
    BGPNeighborAF,
    BGPPeerGroup,
    BGPSession,
    Community,
    CommunityList,
    CommunityListRule,
    EIGRPInstance,
    EIGRPInterface,
    EthernetSegment,
    EthernetSegmentMember,
    ISISInstance,
    ISISInterface,
    LDPInstance,
    OSPFArea,
    OSPFInstance,
    OSPFInterface,
    PolicyRule,
    PrefixList,
    PrefixListRule,
    Redistribution,
    RoutingKeychain,
    RoutingPolicy,
    RoutingPolicyRule,
    RPKICache,
    StaticRoute,
    VTEPMembership,
    normalize_address,
)
from .serializers import (
    ASPathListMiniSerializer,
    ASPathListRuleSerializer,
    ASPathListSerializer,
    BFDProfileMiniSerializer,
    BFDProfileSerializer,
    BGPAddressFamilySerializer,
    BGPInstanceSerializer,
    BGPNeighborAFSerializer,
    BGPPeerGroupMiniSerializer,
    BGPPeerGroupSerializer,
    BGPSessionSerializer,
    CommunityListMiniSerializer,
    CommunityListRuleSerializer,
    CommunityListSerializer,
    CommunityMiniSerializer,
    CommunitySerializer,
    EIGRPInstanceSerializer,
    EIGRPInterfaceSerializer,
    EthernetSegmentMemberSerializer,
    EthernetSegmentSerializer,
    ISISInstanceSerializer,
    ISISInterfaceSerializer,
    LDPInstanceSerializer,
    OSPFAreaMiniSerializer,
    OSPFAreaSerializer,
    OSPFInstanceSerializer,
    OSPFInterfaceSerializer,
    PolicyRuleSerializer,
    PrefixListMiniSerializer,
    PrefixListRuleSerializer,
    PrefixListSerializer,
    RedistributionSerializer,
    ROASerializer,
    RoutingKeychainMiniSerializer,
    RoutingKeychainSerializer,
    RoutingPolicyMiniSerializer,
    RoutingPolicyRuleSerializer,
    RoutingPolicySerializer,
    RPKICacheMiniSerializer,
    RPKICacheSerializer,
    StaticRouteSerializer,
    VTEPMembershipSerializer,
    VTEPSerializer,
)

# Status, description and tags on every list, plus the per-type fields the
# bulk edit offers (#314). The instances share the routinginstance statuses.
_INSTANCE_BULK = BulkEditSpec(
    fields=("status_id", "description"), status_model="routinginstance"
)


class _CatalogViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """A named tenant-wide list: search on name/description, ``?picker=1``
    mini rows, rule count annotated for the list page. A bulk delete keeps
    a row that sessions, instances or policy rules still reference."""

    mini_serializer_class = None
    editable_str_fields = ("description",)
    bulk_edit = BulkEditSpec(fields=("description",))
    bulk_keep_referenced = True
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if (
            self.mini_serializer_class is not None
            and self.action == "list" and self.request
            and self.request.query_params.get("picker") == "1"
        ):
            return self.mini_serializer_class
        return self.serializer_class

    def _search(self, qs, s):
        return qs.filter(
            Q(name__icontains=s) | Q(description__icontains=s) | cf_text_q(qs.model, s)
        )

    def get_queryset(self):
        qs = super().get_queryset().prefetch_related(TAGS)
        if hasattr(qs.model, "rules"):
            qs = qs.annotate(rule_count_annotated=Count("rules", distinct=True))
        if not self.request:
            return qs
        s = self.request.query_params.get("search", "").strip()
        if s:
            qs = self._search(qs, s)
        return qs.distinct()


class PrefixListViewSet(_CatalogViewSet):
    queryset = PrefixList.objects.all().order_by(NATURAL_NAME)
    serializer_class = PrefixListSerializer
    mini_serializer_class = PrefixListMiniSerializer
    clone_fields = ("family", "description", "rules")

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            fam = self.request.query_params.get("family")
            if fam:
                qs = qs.filter(family=fam)
        return qs


class CommunityViewSet(_CatalogViewSet):
    queryset = Community.objects.all().order_by("value")
    serializer_class = CommunitySerializer
    mini_serializer_class = CommunityMiniSerializer
    clone_fields = ("kind", "description")

    def _search(self, qs, s):
        return super()._search(qs, s) | qs.filter(value__icontains=s)

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            kind = self.request.query_params.get("kind")
            if kind:
                qs = qs.filter(kind=kind)
        return qs


class CommunityListViewSet(_CatalogViewSet):
    queryset = CommunityList.objects.all().order_by(NATURAL_NAME)
    serializer_class = CommunityListSerializer
    mini_serializer_class = CommunityListMiniSerializer
    clone_fields = ("kind", "description", "rules")


class ASPathListViewSet(_CatalogViewSet):
    queryset = ASPathList.objects.all().order_by(NATURAL_NAME)
    serializer_class = ASPathListSerializer
    mini_serializer_class = ASPathListMiniSerializer
    clone_fields = ("description", "rules")


class RoutingPolicyViewSet(_CatalogViewSet):
    queryset = RoutingPolicy.objects.all().order_by(NATURAL_NAME)
    serializer_class = RoutingPolicySerializer
    mini_serializer_class = RoutingPolicyMiniSerializer
    clone_fields = ("description", "rules")


class RoutingKeychainViewSet(SecretPSKViewSetMixin, _CatalogViewSet):
    """Keychains. The key is write-only and lives in the secret store; the
    mixin moves it and reveals it under audit."""

    psk_object_label = "Routing keychain"
    queryset = RoutingKeychain.objects.all().order_by(NATURAL_NAME)
    serializer_class = RoutingKeychainSerializer
    mini_serializer_class = RoutingKeychainMiniSerializer
    clone_fields = ("algorithm", "description")
    rbac_action_map = {
        **SecretPSKViewSetMixin.rbac_action_map,
        **BulkEditMixin.rbac_action_map,
    }


# ─── RPKI ────────────────────────────────────────────────────────────────────

class RPKICacheViewSet(SecretPSKViewSetMixin, _CatalogViewSet):
    """RPKI caches. An SSH cache's private key is write-only and lives in the
    secret store; the mixin moves it and reveals it under audit."""

    psk_object_label = "RPKI cache"
    psk_field = "ssh_private_key"
    queryset = RPKICache.objects.all().order_by("preference", NATURAL_NAME)
    serializer_class = RPKICacheSerializer
    mini_serializer_class = RPKICacheMiniSerializer
    clone_fields = ("address", "port", "transport", "preference", "ssh_username",
                    "ssh_host_key", "description")
    rbac_action_map = {
        **SecretPSKViewSetMixin.rbac_action_map,
        **BulkEditMixin.rbac_action_map,
    }

    def _search(self, qs, s):
        return super()._search(qs, s) | qs.filter(address__icontains=s)

    def get_queryset(self):
        return super().get_queryset().annotate(
            bgp_instance_count_annotated=related_count_expr(
                self.request, RPKICache, "bgp_instances")
        )


def slurm_document(roas) -> dict:
    """RFC 8416 SLURM: the ROAs as locally added prefix assertions, no
    filters. Sorted so the same set gives the same file."""
    assertions = []
    for r in sorted(roas, key=lambda r: (":" in r.prefix, r.prefix, r.max_length,
                                         r.origin_asn.asn)):
        row = {"prefix": r.prefix, "maxPrefixLength": r.max_length, "asn": r.origin_asn.asn}
        if r.description:
            row["comment"] = r.description
        assertions.append(row)
    return {
        "slurmVersion": 1,
        "validationOutputFilters": {"prefixFilters": [], "bgpsecFilters": []},
        "locallyAddedAssertions": {
            "prefixAssertions": assertions,
            "bgpsecAssertions": [],
        },
    }


class ROAViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """Locally kept ROAs. Filter with ``?aggregate=``, ``?origin_asn=``,
    ``?family=4|6`` and ``?tag=<slug>``; ``slurm/`` returns the same
    selection as an RFC 8416 SLURM file."""

    queryset = ROA.objects.all()
    serializer_class = ROASerializer
    pagination_class = StandardPagination
    editable_str_fields = ("description",)
    bulk_edit = BulkEditSpec(fields=("description",))
    clone_fields = ("max_length", "origin_asn", "aggregate", "description")

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("origin_asn", "aggregate")
            .prefetch_related(TAGS)
        )
        if not self.request:
            return qs
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            q = (Q(prefix__icontains=s) | Q(description__icontains=s)
                 | cf_text_q(qs.model, s))
            digits = s.upper().removeprefix("AS")
            if digits.isdecimal():
                q |= Q(origin_asn__asn=int(digits))
            qs = qs.filter(q)
        for key, field in (("aggregate", "aggregate_id"), ("origin_asn", "origin_asn_id")):
            v = p.get(key)
            if v:
                try:
                    uuid.UUID(v)
                except ValueError as exc:
                    raise ValidationError({key: "Not a valid id."}) from exc
                qs = qs.filter(**{field: v})
        fam = p.get("family")
        if fam == "4":
            qs = qs.exclude(prefix__contains=":")
        elif fam == "6":
            qs = qs.filter(prefix__contains=":")
        return apply_tag_filter(qs, self.request)

    @action(detail=False, methods=["get"], url_path="slurm")
    def slurm(self, request):
        """The tenant's ROAs - or those of ``?aggregate=`` / ``?tag=`` - as a
        SLURM file download. Needs ``roa.view``, like the list."""
        doc = slurm_document(self.filter_queryset(self.get_queryset()))
        resp = HttpResponse(
            json.dumps(doc, indent=2) + "\n", content_type="application/json"
        )
        resp["Content-Disposition"] = 'attachment; filename="danbyte-slurm.json"'
        return resp


# ─── Rule rows ───────────────────────────────────────────────────────────────

class _RuleViewSet(TenantScopedViewSet):
    """A rule row on its own - no tenant column, scoped through its list.
    Filter with ``?<parent>=``."""

    parent = ""
    tenant_field = None
    pagination_class = StandardPagination

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(**{f"{self.parent}__tenant": tenant})
        if self.request:
            pid = self.request.query_params.get(self.parent)
            if pid:
                qs = qs.filter(**{f"{self.parent}_id": pid})
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        parent = serializer.validated_data.get(self.parent) or (
            getattr(serializer.instance, self.parent) if serializer.instance else None
        )
        if parent is None or parent.tenant_id != tenant.id:
            raise ValidationError({f"{self.parent}_id": "Pick a list in the current tenant."})

    def perform_create(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()


class PrefixListRuleViewSet(_RuleViewSet):
    parent = "prefix_list"
    queryset = PrefixListRule.objects.select_related("prefix_list", "prefix_obj").order_by("sequence")
    serializer_class = PrefixListRuleSerializer


class CommunityListRuleViewSet(_RuleViewSet):
    parent = "community_list"
    queryset = (
        CommunityListRule.objects.select_related("community_list")
        .prefetch_related("communities").order_by("sequence")
    )
    serializer_class = CommunityListRuleSerializer


class ASPathListRuleViewSet(_RuleViewSet):
    parent = "as_path_list"
    queryset = ASPathListRule.objects.select_related("as_path_list").order_by("sequence")
    serializer_class = ASPathListRuleSerializer


class RoutingPolicyRuleViewSet(_RuleViewSet):
    parent = "policy"
    queryset = (
        RoutingPolicyRule.objects.select_related("policy", "match_next_hop")
        .prefetch_related(
            "match_prefix_lists", "match_community_lists", "match_as_path_lists",
            "set_communities",
        )
        .order_by("sequence")
    )
    serializer_class = RoutingPolicyRuleSerializer


# ─── Static routes ───────────────────────────────────────────────────────────

class StaticRouteViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """Static routes per device or VM. Filter with ``?device=``,
    ``?virtual_machine=``, ``?vrf=``
    (``global`` for the global table), ``?kind=``, ``?status=``,
    ``?prefix_obj=``, ``?site=``."""

    editable_str_fields = ("description",)
    editable_bool_fields = ("bfd",)
    editable_int_fields = ("distance", "metric", "tag", "table")
    bulk_edit = BulkEditSpec(
        fields=("status_id", "description", "vrf_id", "next_hop", "distance")
    )
    queryset = StaticRoute.objects.all()
    serializer_class = StaticRouteSerializer
    pagination_class = StandardPagination
    clone_fields = ("device", "virtual_machine", "vrf", "kind", "next_hop",
                    "next_hop_interface", "next_hop_vm_interface",
                    "next_hop_vrf", "table", "distance", "metric", "tag", "bfd", "status")

    def normalize_bulk_updates(self, updates):
        # Written as the box prints it, as a PATCH writes it; a bad address
        # is left for the per-row check to refuse by name.
        if updates.get("next_hop"):
            try:
                updates = {**updates, "next_hop": normalize_address(updates["next_hop"])}
            except DjangoValidationError:
                pass
        return updates

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("device__site", "virtual_machine__site", "vrf", "prefix_obj",
                            "next_hop_interface__device", "next_hop_vm_interface__vm",
                            "next_hop_vrf", "status")
            .prefetch_related(TAGS)
        )
        if not self.request:
            return qs
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            qs = qs.filter(
                Q(prefix__icontains=s) | Q(next_hop__icontains=s)
                | Q(description__icontains=s) | Q(device__name__icontains=s)
                | Q(virtual_machine__name__icontains=s)
                | Q(next_hop_interface__name__icontains=s)
                | Q(next_hop_vm_interface__name__icontains=s) | cf_text_q(qs.model, s)
            )
        for key, field in (
            ("device", "device_id"),
            ("virtual_machine", "virtual_machine_id"),
            ("kind", "kind"),
            ("status", "status_id"),
            ("prefix_obj", "prefix_obj_id"),
            ("next_hop_interface", "next_hop_interface_id"),
            ("next_hop_vm_interface", "next_hop_vm_interface_id"),
        ):
            v = p.get(key)
            if v:
                qs = qs.filter(**{field: v})
        if p.get("site"):
            qs = qs.filter(site_in_q(SITE_PATHS["staticroute"], [p["site"]]))
        vrf = p.get("vrf")
        if vrf == "global":
            qs = qs.filter(vrf__isnull=True)
        elif vrf:
            qs = qs.filter(vrf_id=vrf)
        if p.get("table"):
            qs = qs.filter(table=p["table"])
        return qs.distinct()


# ─── Policy routing ──────────────────────────────────────────────────────────

class PolicyRuleViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """``ip rule`` rows per device or VM. Filter with ``?device=``,
    ``?virtual_machine=``, ``?family=``, ``?action=``, ``?table=``, ``?vrf=``,
    ``?status=``, ``?site=``."""

    editable_str_fields = ("description",)
    editable_bool_fields = ("invert",)
    editable_int_fields = ("priority", "table", "fwmark")
    bulk_edit = BulkEditSpec(fields=("status_id", "description"), status_model="staticroute")
    queryset = PolicyRule.objects.all()
    serializer_class = PolicyRuleSerializer
    pagination_class = StandardPagination
    clone_fields = ("device", "virtual_machine", "family", "action", "table", "vrf",
                    "from_prefix", "to_prefix", "iif", "oif", "vm_iif", "vm_oif",
                    "fwmark", "invert", "status")

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("device__site", "virtual_machine__site", "vrf",
                            "iif__device", "oif__device", "vm_iif__vm", "vm_oif__vm",
                            "status")
            .prefetch_related(TAGS)
        )
        if not self.request:
            return qs
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            q = (Q(from_prefix__icontains=s) | Q(to_prefix__icontains=s)
                 | Q(description__icontains=s) | Q(device__name__icontains=s)
                 | Q(virtual_machine__name__icontains=s) | cf_text_q(qs.model, s))
            if s.isdecimal():
                q |= Q(priority=int(s)) | Q(table=int(s))
            qs = qs.filter(q)
        for key, field in (
            ("device", "device_id"), ("virtual_machine", "virtual_machine_id"),
            ("family", "family"), ("action", "action"), ("table", "table"),
            ("status", "status_id"),
        ):
            v = p.get(key)
            if v:
                qs = qs.filter(**{field: v})
        if p.get("vrf"):
            qs = qs.filter(vrf_id=p["vrf"])
        if p.get("site"):
            qs = qs.filter(site_in_q(SITE_PATHS["policyrule"], [p["site"]]))
        return qs.distinct()


# ─── BGP ─────────────────────────────────────────────────────────────────────

class BGPInstanceViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """``router bgp`` per device and table. Filter with ``?device=``,
    ``?vrf=`` (``global``), ``?asn=``, ``?site=``, ``?status=``."""

    editable_str_fields = ("description", "router_id", "cluster_id")
    editable_bool_fields = ("bfd", "graceful_restart")
    bulk_edit = _INSTANCE_BULK
    queryset = BGPInstance.objects.all()
    serializer_class = BGPInstanceSerializer
    pagination_class = StandardPagination
    clone_fields = ("vrf", "asn", "cluster_id", "graceful_restart", "bfd", "status",
                    "distance_ebgp", "distance_ibgp", "distance_local",
                    "bestpath_multipath_relax")

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("device__site", "virtual_machine__site", "vrf", "asn", "status")
            .prefetch_related(
                TAGS, "address_families__import_policy",
                "address_families__export_policy",
                "address_families__redistributions__policy",
                "rpki_caches",
            )
            .annotate(session_count_annotated=Count("sessions", distinct=True))
            # A GROUP BY query ignores Meta.ordering: page in a stable order
            # (#488), VM-hosted instances after the devices, id last.
            .order_by("device__name", "virtual_machine__name", "vrf__name", "pk")
        )
        if not self.request:
            return qs
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            qs = qs.filter(
                Q(device__name__icontains=s) | Q(virtual_machine__name__icontains=s)
                | Q(asn__asn__icontains=s)
                | Q(router_id__icontains=s) | Q(description__icontains=s)
                | Q(vrf__name__icontains=s) | cf_text_q(qs.model, s)
            )
        for key, field in (
            ("device", "device_id"), ("virtual_machine", "virtual_machine_id"),
            ("asn", "asn_id"), ("status", "status_id"),
        ):
            v = p.get(key)
            if v:
                qs = qs.filter(**{field: v})
        if p.get("site"):
            qs = qs.filter(site_in_q(SITE_PATHS["bgpinstance"], [p["site"]]))
        vrf = p.get("vrf")
        if vrf == "global":
            qs = qs.filter(vrf__isnull=True)
        elif vrf:
            qs = qs.filter(vrf_id=vrf)
        return qs.distinct()


class BGPAddressFamilyViewSet(_RuleViewSet):
    """Address families of an instance. Filter with ``?instance=``."""

    parent = "instance"
    queryset = (
        BGPAddressFamily.objects.select_related("instance", "import_policy", "export_policy")
        .prefetch_related("redistributions__policy").order_by("afi_safi")
    )
    serializer_class = BGPAddressFamilySerializer


class RedistributionViewSet(TenantScopedViewSet):
    """Redistribution rows. Filter with ``?bgp_af=``."""

    tenant_field = None
    queryset = Redistribution.objects.select_related(
        "bgp_af", "ospf_instance", "isis_instance", "eigrp_instance", "policy"
    ).order_by("source")
    serializer_class = RedistributionSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(
            Q(bgp_af__instance__tenant=tenant) | Q(ospf_instance__tenant=tenant)
            | Q(isis_instance__tenant=tenant) | Q(eigrp_instance__tenant=tenant)
        )
        if self.request:
            for key in ("bgp_af", "ospf_instance", "isis_instance", "eigrp_instance"):
                v = self.request.query_params.get(key)
                if v:
                    qs = qs.filter(**{f"{key}_id": v})
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        vd = serializer.validated_data
        parents = [
            vd.get(k) or (getattr(serializer.instance, k) if serializer.instance else None)
            for k in ("bgp_af", "ospf_instance", "isis_instance", "eigrp_instance")
        ]
        present = [p for p in parents if p is not None]
        if len(present) != 1:
            raise ValidationError({"detail": "A redistribution has exactly one parent."})
        parent = present[0]
        owner = parent.instance.tenant_id if hasattr(parent, "instance") else parent.tenant_id
        if owner != tenant.id:
            raise ValidationError({"detail": "Pick a parent in the current tenant."})

    def perform_create(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()


_AF_PREFETCH = (
    "afs__import_policy", "afs__export_policy", "afs__prefix_list_in",
    "afs__prefix_list_out", "afs__default_originate_policy",
)


class BGPNeighborAFViewSet(TenantScopedViewSet):
    """Address-family rows of sessions and peer groups. Filter with
    ``?session=``, ``?peer_group=``, ``?afi_safi=``."""

    tenant_field = None
    queryset = BGPNeighborAF.objects.select_related(
        "session__instance__device", "session__instance__virtual_machine",
        "session__peer_group", "peer_group", "import_policy", "export_policy",
        "prefix_list_in", "prefix_list_out", "default_originate_policy",
    ).order_by("afi_safi")
    serializer_class = BGPNeighborAFSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(Q(session__tenant=tenant) | Q(peer_group__tenant=tenant))
        if self.request:
            for key in ("session", "peer_group"):
                v = self.request.query_params.get(key)
                if v:
                    qs = qs.filter(**{f"{key}_id": v})
            afi = self.request.query_params.get("afi_safi")
            if afi:
                qs = qs.filter(afi_safi=afi)
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        vd = serializer.validated_data
        inst = serializer.instance
        parent = (vd.get("session") or vd.get("peer_group")
                  or (inst.parent if inst is not None else None))
        if parent is None or parent.tenant_id != tenant.id:
            raise ValidationError({"session_id": "Pick a neighbour in the current tenant."})

    def perform_create(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()


class BGPPeerGroupViewSet(_CatalogViewSet):
    queryset = BGPPeerGroup.objects.all().order_by(NATURAL_NAME)
    serializer_class = BGPPeerGroupSerializer
    mini_serializer_class = BGPPeerGroupMiniSerializer
    clone_fields = ("description", "remote_asn", "remote_asn_mode", "local_asn",
                    "update_source", "address_families", "import_policy",
                    "export_policy", "bfd", "ebgp_multihop", "next_hop_self",
                    "route_reflector_client", "send_community", "keepalive",
                    "hold_time", "keychain", "capability_extended_nexthop",
                    "ttl_security_hops", "default_originate",
                    "default_originate_policy", "extra")

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("local_asn", "import_policy", "export_policy", "keychain")
            .prefetch_related(*_AF_PREFETCH)
            .annotate(session_count_annotated=related_count_expr(
                self.request, BGPPeerGroup, "sessions"))
        )
        if self.request:
            asn = self.request.query_params.get("remote_asn")
            if asn:
                qs = qs.filter(remote_asn=asn)
        return qs


class BGPSessionViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """Neighbours. Filter with ``?instance=``, ``?device=``, ``?site=``,
    ``?asn=`` (the local instance's), ``?remote_asn=``, ``?peer_group=``,
    ``?peer_device=``, ``?status=``, ``?af=``."""

    editable_str_fields = ("description", "name")
    editable_int_fields = ("remote_asn", "keepalive", "hold_time", "ebgp_multihop")
    bulk_edit = BulkEditSpec(fields=(
        "status_id", "description", "peer_group_id", "bfd_profile_id", "keychain_id",
        "import_policy_id", "export_policy_id",
    ))
    queryset = BGPSession.objects.all()
    serializer_class = BGPSessionSerializer
    pagination_class = StandardPagination
    rbac_action_map = {**BulkEditMixin.rbac_action_map, "create_peer": "add"}
    clone_fields = ("instance", "peer_group", "remote_asn", "remote_asn_mode",
                    "local_asn", "local_address", "address_families",
                    "import_policy", "export_policy", "bfd", "ebgp_multihop",
                    "next_hop_self", "route_reflector_client", "send_community",
                    "keepalive", "hold_time", "keychain", "status",
                    "capability_extended_nexthop", "ttl_security_hops",
                    "default_originate", "default_originate_policy", "extra")

    def get_queryset(self):
        qs = (
            super().get_queryset()
            # Not all of them as joins: PostgreSQL then plans for seconds.
            .select_related(
                "instance__device", "instance__virtual_machine", "instance__vrf",
                "instance__asn", "status",
            )
            .prefetch_related(
                TAGS, *_AF_PREFETCH, "interface__device", "vm_interface__vm",
                "peer_group__import_policy", "peer_group__export_policy",
                "peer_group__keychain", "peer_group__local_asn",
                "local_asn", "local_address__assigned_interface",
                "remote_address_obj", "peer_device", "peer_session__instance__device",
                "peer_session__instance__virtual_machine",
                "import_policy", "export_policy", "keychain",
            )
        )
        if not self.request:
            return qs
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            qs = qs.filter(
                Q(name__icontains=s) | Q(remote_address__icontains=s)
                | Q(interface__name__icontains=s) | Q(vm_interface__name__icontains=s)
                | Q(description__icontains=s)
                | Q(instance__device__name__icontains=s)
                | Q(instance__virtual_machine__name__icontains=s)
                | Q(peer_device__name__icontains=s) | Q(peer_group__name__icontains=s)
                | cf_text_q(qs.model, s)
            )
            if s.isdecimal():
                qs = qs | super().get_queryset().filter(
                    Q(remote_asn=int(s)) | Q(instance__asn__asn=int(s))
                )
        for key, field in (
            ("instance", "instance_id"), ("device", "instance__device_id"),
            ("virtual_machine", "instance__virtual_machine_id"), ("asn", "instance__asn_id"),
            ("remote_asn", "remote_asn"), ("peer_group", "peer_group_id"),
            ("peer_device", "peer_device_id"), ("status", "status_id"),
        ):
            v = p.get(key)
            if v:
                qs = qs.filter(**{field: v})
        if p.get("site"):
            qs = qs.filter(site_in_q(SITE_PATHS["bgpsession"], [p["site"]]))
        vrf = p.get("vrf")
        if vrf == "global":
            qs = qs.filter(instance__vrf__isnull=True)
        elif vrf:
            qs = qs.filter(instance__vrf_id=vrf)
        af = p.get("af")
        if af:
            qs = qs.filter(Q(address_families__contains=[af]) | Q(peer_group__address_families__contains=[af]))
        return qs.distinct()

    @action(detail=True, methods=["post"], url_path="create-peer")
    def create_peer(self, request, pk=None):
        """Write the mirror session on the peer device and link both ends.
        Needs a peer device with an instance in the same table, this side's
        local address, and a far address Danbyte knows."""
        from django.db import transaction

        from api.models import IPAddress

        s = self.get_object()
        if s.peer_session_id:
            raise ValidationError({"detail": "This session already has its far end."})
        if not s.peer_device_id:
            raise ValidationError({"peer_device_id": "Set the peer device first."})
        if not s.local_address_id:
            raise ValidationError({"local_address_id": "Set this side's local address first."})
        far_ip = s.remote_address_obj
        if far_ip is None and s.remote_address:
            far_ip = IPAddress.objects.filter(
                tenant_id=s.tenant_id, ip_address=s.remote_address, vrf_id=s.instance.vrf_id,
                assigned_device_id=s.peer_device_id,
            ).first()
        if far_ip is None:
            raise ValidationError({"remote_address": "The far address is not on the peer device in IPAM."})
        # The far instance is in this table as a rule. Across a VRF-lite
        # handoff it is in the table the far address's interface routes in
        # (global without a VRF) - the one the mirror's local address passes.
        tables = [s.instance.vrf_id]
        if far_ip.assigned_interface_id and far_ip.assigned_interface.device_id == s.peer_device_id:
            tables.append(far_ip.assigned_interface.vrf_id)
        tables.append(far_ip.vrf_id)
        far_inst = None
        for vrf_id in dict.fromkeys(tables):
            far_inst = BGPInstance.objects.filter(
                device_id=s.peer_device_id, vrf_id=vrf_id
            ).first()
            if far_inst is not None:
                break
        if far_inst is None:
            raise ValidationError({"peer_device_id": "The peer device has no BGP instance in this table."})
        eff = s.effective()
        with transaction.atomic():
            mirror = BGPSession(
                tenant_id=s.tenant_id, instance=far_inst, name=s.name,
                peer_group=None,
                remote_asn=s.instance.asn.asn, remote_asn_mode="asn",
                local_address=far_ip, remote_address=s.local_address.ip_address,
                remote_address_obj=s.local_address, peer_device=s.instance.device,
                address_families=list(eff["address_families"] or []),
                bfd=eff["bfd"], ebgp_multihop=eff["ebgp_multihop"],
                keepalive=eff["keepalive"], hold_time=eff["hold_time"],
                send_community=eff["send_community"] or "", keychain=eff["keychain"],
                status=s.status, description=s.description,
            )
            mirror.full_clean()
            mirror.save()
            mirror.peer_session = s
            mirror.save(update_fields=["peer_session"])
            s.peer_session = mirror
            s.save(update_fields=["peer_session"])
        return Response(BGPSessionSerializer(mirror, context={"request": request}).data,
                        status=201)


# ─── OSPF / IS-IS ────────────────────────────────────────────────────────────

class BFDProfileViewSet(_CatalogViewSet):
    queryset = BFDProfile.objects.all().order_by(NATURAL_NAME)
    serializer_class = BFDProfileSerializer
    mini_serializer_class = BFDProfileMiniSerializer
    clone_fields = ("min_tx", "min_rx", "multiplier", "echo", "description")


class OSPFAreaViewSet(_CatalogViewSet):
    queryset = OSPFArea.objects.all().order_by(NATURAL_NAME)
    serializer_class = OSPFAreaSerializer
    mini_serializer_class = OSPFAreaMiniSerializer
    clone_fields = ("kind", "description")

    def _search(self, qs, s):
        return super()._search(qs, s) | qs.filter(area_id__icontains=s)

    def get_queryset(self):
        return super().get_queryset().annotate(
            interface_count_annotated=related_count_expr(
                self.request, OSPFArea, "interfaces")
        )


class _IGPInstanceViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """Filter with ``?device=``, ``?virtual_machine=``, ``?vrf=`` (``global``),
    ``?site=``, ``?status=``."""

    editable_str_fields = ("description",)
    editable_bool_fields = ("bfd",)
    bulk_edit = dataclasses.replace(
        _INSTANCE_BULK, fields=("status_id", "description", "vrf_id")
    )
    pagination_class = StandardPagination
    text_search_fields: tuple = ()

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("device__site", "virtual_machine__site", "vrf", "status")
            .prefetch_related(TAGS, "redistributions__policy")
            .annotate(interface_count_annotated=Count("interfaces", distinct=True))
            # A GROUP BY query ignores Meta.ordering: page in a stable order
            # (#488) - the model's own, with the VM and id as tie-breakers.
            .order_by(*_stable_order(self.queryset.model))
        )
        if not self.request:
            return qs
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            q = (Q(device__name__icontains=s) | Q(virtual_machine__name__icontains=s)
                 | Q(description__icontains=s) | cf_text_q(qs.model, s))
            for f in self.text_search_fields:
                q |= Q(**{f"{f}__icontains": s})
            qs = qs.filter(q)
        for key, field in (
            ("device", "device_id"), ("virtual_machine", "virtual_machine_id"),
            ("status", "status_id"),
        ):
            v = p.get(key)
            if v:
                qs = qs.filter(**{field: v})
        if p.get("site"):
            qs = qs.filter(site_in_q(SITE_PATHS[qs.model._meta.model_name], [p["site"]]))
        vrf = p.get("vrf")
        if vrf == "global":
            qs = qs.filter(vrf__isnull=True)
        elif vrf:
            qs = qs.filter(vrf_id=vrf)
        return qs.distinct()


def _stable_order(model) -> list[str]:
    """``Meta.ordering`` with the VM name after the device name, and the pk
    last, so equal keys never swap places between pages."""
    out = []
    for f in model._meta.ordering:
        out.append(f)
        if f == "device__name":
            out.append("virtual_machine__name")
    return [*out, "pk"]


class OSPFInstanceViewSet(_IGPInstanceViewSet):
    queryset = OSPFInstance.objects.all().prefetch_related(
        "interfaces__interface__device", "interfaces__vm_interface__vm", "interfaces__area",
        "interfaces__keychain",
    )
    serializer_class = OSPFInstanceSerializer
    text_search_fields = ("process_id", "router_id", "vrf__name")
    editable_str_fields = ("description", "router_id", "process_id")
    editable_bool_fields = ("bfd", "passive_by_default", "default_originate")
    clone_fields = ("vrf", "process_id", "version", "reference_bandwidth",
                    "passive_by_default", "default_originate", "bfd", "status")


class ISISInstanceViewSet(_IGPInstanceViewSet):
    queryset = ISISInstance.objects.all().select_related("keychain").prefetch_related(
        "interfaces__interface__device", "interfaces__vm_interface__vm", "interfaces__keychain"
    )
    serializer_class = ISISInstanceSerializer
    text_search_fields = ("process", "net")
    editable_str_fields = ("description", "process", "net")
    clone_fields = ("vrf", "process", "level", "metric_style", "bfd",
                    "authentication", "keychain", "status",
                    "lsp_gen_interval", "spf_interval", "lsp_mtu", "overload_on_startup",
                    "spf_init_delay", "spf_short_delay", "spf_long_delay",
                    "spf_holddown", "spf_time_to_learn", "log_adjacency_changes",
                    "default_originate_ipv4", "default_originate_ipv6")


class OSPFInterfaceViewSet(_RuleViewSet):
    """Interfaces enrolled in an OSPF instance. Filter with ``?instance=``,
    ``?interface=``, ``?area=``."""

    parent = "instance"
    queryset = OSPFInterface.objects.select_related(
        "instance__device", "instance__virtual_machine", "interface__device",
        "vm_interface__vm", "area", "keychain"
    ).order_by(natural("interface__name"))
    serializer_class = OSPFInterfaceSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            for key in ("interface", "area"):
                v = self.request.query_params.get(key)
                if v:
                    qs = qs.filter(**{f"{key}_id": v})
        return qs


class ISISInterfaceViewSet(_RuleViewSet):
    """Interfaces enrolled in an IS-IS instance. Filter with ``?instance=``,
    ``?interface=``."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"interface_id": "interface"}

    parent = "instance"
    queryset = ISISInterface.objects.select_related(
        "instance__device", "instance__virtual_machine", "interface__device",
        "vm_interface__vm", "keychain"
    ).order_by(natural("interface__name"))
    serializer_class = ISISInterfaceSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            v = self.request.query_params.get("interface")
            if v:
                qs = qs.filter(interface_id=v)
        return qs


class EIGRPInstanceViewSet(_IGPInstanceViewSet):
    queryset = EIGRPInstance.objects.all().prefetch_related(
        "interfaces__interface__device", "interfaces__vm_interface__vm", "interfaces__keychain"
    )
    serializer_class = EIGRPInstanceSerializer
    text_search_fields = ("name", "router_id", "vrf__name")
    editable_str_fields = ("description", "router_id", "name", "k_values")
    editable_bool_fields = ("bfd", "passive_by_default", "stub")
    clone_fields = ("vrf", "asn", "name", "k_values", "variance", "maximum_paths",
                    "passive_by_default", "stub", "bfd", "status")


class EIGRPInterfaceViewSet(_RuleViewSet):
    """Interfaces enrolled in an EIGRP instance. Filter with ``?instance=``,
    ``?interface=``."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"interface_id": "interface"}

    parent = "instance"
    queryset = EIGRPInterface.objects.select_related(
        "instance__device", "instance__virtual_machine", "interface__device",
        "vm_interface__vm", "keychain"
    ).order_by(natural("interface__name"))
    serializer_class = EIGRPInterfaceSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            v = self.request.query_params.get("interface")
            if v:
                qs = qs.filter(interface_id=v)
        return qs


# ─── Overlay: VTEPs ──────────────────────────────────────────────────────────

class VTEPViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """One per device. Filter with ``?device=``, ``?site=``, ``?l2vpn=``
    (VTEPs carrying that overlay), ``?status=``."""

    editable_str_fields = ("description", "anycast_gateway_mac")
    editable_bool_fields = ("arp_suppression",)
    bulk_edit = BulkEditSpec(fields=("status_id", "description"))
    queryset = VTEP.objects.all()
    serializer_class = VTEPSerializer
    pagination_class = StandardPagination
    clone_fields = ("anycast_gateway_mac", "arp_suppression", "status")

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("device__site", "source_interface__device", "source_ip",
                            "anycast_ip", "status")
            .prefetch_related(
                TAGS, "memberships__l2vpn__vrf", "memberships__vlan",
                "memberships__interface__device",
                "memberships__l2vpn__terminations__vlan",
            )
        )
        if not self.request:
            return qs
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            qs = qs.filter(
                Q(device__name__icontains=s) | Q(description__icontains=s)
                | Q(source_ip__ip_address__icontains=s) | cf_text_q(qs.model, s)
            )
        for key, field in (
            ("device", "device_id"), ("site", "device__site_id"),
            ("status", "status_id"), ("l2vpn", "memberships__l2vpn_id"),
        ):
            v = p.get(key)
            if v:
                qs = qs.filter(**{field: v})
        return qs.distinct()


class VTEPMembershipViewSet(_RuleViewSet):
    """The VNIs a VTEP serves. Filter with ``?vtep=``, ``?l2vpn=``."""

    parent = "vtep"
    queryset = VTEPMembership.objects.select_related(
        "vtep__device", "l2vpn__vrf", "vlan", "interface__device"
    ).prefetch_related("l2vpn__terminations__vlan")
    serializer_class = VTEPMembershipSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            v = self.request.query_params.get("l2vpn")
            if v:
                qs = qs.filter(l2vpn_id=v)
        return qs


# ─── EVPN multihoming / MPLS ─────────────────────────────────────────────────

class EthernetSegmentViewSet(_CatalogViewSet):
    """Filter with ``?device=`` (segments with a port on that device) and
    ``?interface=``."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device", "interface_id": "interface"}

    queryset = EthernetSegment.objects.all().order_by(NATURAL_NAME)
    serializer_class = EthernetSegmentSerializer
    clone_fields = ("df_preference", "description")

    def _search(self, qs, s):
        return super()._search(qs, s) | qs.filter(
            Q(esi__icontains=s) | Q(sys_mac__icontains=s)
        )

    def get_queryset(self):
        qs = super().get_queryset().prefetch_related(
            "interfaces__device", "members__interface__device"
        )
        if not self.request:
            return qs
        p = self.request.query_params
        device = p.get("device")
        if device:
            qs = qs.filter(interfaces__device_id=device)
        iface = p.get("interface")
        if iface:
            qs = qs.filter(interfaces__id=iface)
        return qs.distinct()


class EthernetSegmentMemberViewSet(_RuleViewSet):
    """One port in a segment and its own DF preference. Filter with
    ``?segment=``, ``?device=``, ``?interface=``."""

    parent = "segment"
    queryset = EthernetSegmentMember.objects.select_related(
        "segment", "interface__device"
    ).order_by("segment__name", "interface__device__name", "interface__name")
    serializer_class = EthernetSegmentMemberSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            p = self.request.query_params
            if p.get("device"):
                qs = qs.filter(interface__device_id=p["device"])
            if p.get("interface"):
                qs = qs.filter(interface_id=p["interface"])
        return qs


class LDPInstanceViewSet(BulkEditMixin, CloneableMixin, TenantScopedViewSet):
    """One per device. Filter with ``?device=``, ``?site=``, ``?status=``."""

    editable_str_fields = ("description", "router_id", "transport_address")
    editable_bool_fields = ("bfd",)
    bulk_edit = _INSTANCE_BULK
    queryset = LDPInstance.objects.all().order_by("device__name")
    serializer_class = LDPInstanceSerializer
    pagination_class = StandardPagination
    clone_fields = ("label_allocation", "bfd", "status")

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("device__site", "status", "bfd_profile")
            .prefetch_related(TAGS, "interfaces__device")
        )
        if not self.request:
            return qs
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            qs = qs.filter(
                Q(device__name__icontains=s) | Q(router_id__icontains=s)
                | Q(description__icontains=s) | cf_text_q(qs.model, s)
            )
        for key, field in (
            ("device", "device_id"), ("status", "status_id"), ("site", "device__site_id"),
        ):
            v = p.get(key)
            if v:
                qs = qs.filter(**{field: v})
        return qs.distinct()
