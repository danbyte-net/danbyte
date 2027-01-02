"""DRF viewsets - JSON endpoints for the v2 React frontend.

Scoped to the user's active tenant via ``_get_active_tenant`` (same rule
the old Django UI used) so a user can never see another tenant's data.
"""
from __future__ import annotations

import re
import time
import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, transaction
from django.db.models.functions import Coalesce
from django.db.models import Count, Exists, OuterRef, Prefetch, ProtectedError, Q, Subquery
from django.utils.html import escape
from django.utils.text import slugify
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import permissions, serializers, status as drf_status, viewsets
from rest_framework.decorators import (
    action,
    api_view,
    permission_classes as drf_permission_classes,
)
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from audit.bulk import apply_and_log_bulk_tags, log_bulk_delete, log_bulk_update
from auth_api import working_site
from auth_api.drf import RBACViewSetMixin, restrict_for_view
from auth_api.people_scope import current as people_now
from core import numbers, tenant_lock
from core.body_fields import NamesUnknownFieldsMixin
from core.errors import NETWORK_ERRORS, public_error
from core.json_body import text_of
from core.models import Organization, Tag, Tenant, TenantGroup
from core.tags import TAGS, tags_of
from customization.models import CustomField, CustomFieldGroup
from danbyte_checks import patterns
from routing.models import RoutingKeychain
from .catalog_slug import check_name_and_slug
from .catalog_copies import COPY_ACTIONS, LocalCopyMixin
from .bulk_delete import MAX_IDS, SafeBulkDeleteMixin, bulk_ids
from .bulk_edit import BulkEditMixin, BulkEditSpec
from .text_versions import TemplateCheckMixin, TextVersionsMixin
from .type_copy_views import COPY_RBAC_ACTIONS, DeviceTypeCopyMixin, ModuleTypeCopyMixin
# Re-exported: these lived here before api.bulk_update.
from .bulk_update import (  # noqa: F401
    BulkUpdateMixin,
    FieldWriteAllowList,
    _bulk_status_offered,
)
from .bulk_validation import clean_bulk_updates
from . import key_exchange, listed
from .list_table import TableListMixin
from .real_size import reach_lookups
from .site_equipment import SiteEquipmentMixin
from .stock_views import InventoryMoveMixin, ModuleRemoveMixin
from .edit_version import EditVersionMixin, versioned_bulk
from .filters import apply_tag_filter
from .floor_plan_from_map import FromMapRequestSerializer
from .natural import natural, natural_key
from .prefix_space_views import PrefixSpaceMixin
from .pagination import StablePagination, StandardResultsSetPagination
from .visible_counts import (
    path_count_expr,
    related_count_expr,
    tagged_count_expr,
    tenant_count_expr,
    view_filter,
)
from .parsers import ObjectJSONParser
from .cf_search import cf_text_q
from . import (
    capacity,
    detail_counts,
    elevation_pdf,
    floor_plan_pdf,
    floor_plan_report,
    list_specs,
    object_report,
    ip_usage,
    revision_scope,
    scene_geo,
    software_target,
    software_versions,
    support_coverage,
)
from .applications import software_end_annotations
from .face_ports import FACE_PORT_KINDS
from .port_state import (
    FacePortLoader,
    FaceplateParts,
    PeerScope,
    cable_state,
    component_queryset,
    interface_state,
    snmp_observed,
)
from .module_fit import align_ports
from .models import (
    _TEMPLATE_MARKER_KIND,
    normalise_ip_term,
    Antenna,
    AntennaTemplate,
    Aggregate, ASN, AuxPort, AuxPortTemplate,
    Cable, CableRoute, CableType, CableTypePart, Circuit, CircuitTermination,
    CircuitType, Cluster,
    ClusterGroup, ClusterType,
    VirtualMachineGroup,
    ConsolePort, ConsolePortTemplate, ConsoleServerPort,
    ConsoleServerPortTemplate,
    Contact, ContactAssignment, ContactGroup, ContactRole, Device, DeviceType,
    FHRPGroup, FHRPGroupAssignment,
    FiberSettings,
    rename_marker_refs,
    AreaType, BuildingMaterial, FloorPlan, FloorPlanArea, FloorPlanLabel, FloorPlanRaisedFloorArea,
    SensitivityLabel,
    FloorPlanStack,
    FloorPlanTile, FloorPlanTray, FloorPlanWall, FloorTileType, SiteMarker, TrayLaneSet, TrayType,
    FrontPort, FrontPortTemplate,
    InterfaceTemplate, DeviceTypeService,
    InstalledSoftware, IPAddress, IPRange, IPRole, PrefixRole, Status, Interface, MACAddress,
    Manufacturer,
    DeviceBay, DeviceBayTemplate, InventoryItem, InventoryItemTemplate,
    TopologyView,
    Module,
    ModuleBay, ModuleBayTemplate, ModuleInterfaceTemplate, ModulePowerPortTemplate,
    ModuleFrontPortTemplate, ModuleRearPortTemplate,
    ModuleType,
    NATRule,
    ModuleBayCovered, ModuleInstallConflict, ModuleRemovalUnconfirmed, install_module_report,
    reinstall_module, uninstall_module,
    CableTermination, PortReservation,
    CoolingFeed, CoolingIntake, CoolingIntakeTemplate, CoolingOutflow,
    CoolingOutflowTemplate, CoolingSource,
    PowerFeed, PowerOutlet, PowerOutletTemplate, PowerPanel, PowerPort,
    PowerPortTemplate, Prefix, Provider, ProviderNetwork, RearPort,
    RearPortTemplate,
    Cabinet, CabinetRole, CabinetType,
    DeviceRole, Platform, PlatformGroup, Rack, RackRole, RackType, RackTypeAccessory, RIR, RouteTarget, Service, ServiceTemplate, Site, VirtualDisk, VirtualMachine, VirtualSwitch, VMInterface, VLAN, VLANGroup, VRF, Zone,
    WirelessLAN, WirelessLANGroup,
    Tunnel, TunnelGroup, TunnelTermination, IPSecProfile,
    L2VPN, L2VPNTermination, Station, VirtualChassis,
    Region, Location, LocationType, Room, ConfigBundle, ConfigContext, ExportTemplate,
    LabelTemplate,
    Document, DocumentCategory,
    materialize_device_components, resolve_config_template,
    sync_positional_interface_names,
    diff_device_components, sync_device_components,
)
from .serializers import (
    FAR_END_PREFETCH,
    AntennaSerializer,
    AntennaTemplateSerializer,
    CableRouteSerializer,
    CableSerializer,
    CableTypeMiniSerializer,
    CableTypeSerializer,
    FiberSettingsSerializer,
    FloorPlanDrawingUnitsSerializer,
    FloorPlanMiniSerializer,
    FloorPlanAreaSerializer,
    FloorPlanLabelSerializer,
    FloorPlanRaisedFloorAreaSerializer,
    CableTraySerializer,
    FloorPlanTraySerializer,
    TrayLaneSetSerializer,
    TrayTypeMiniSerializer,
    TrayTypeSerializer,
    FloorPlanWallSerializer,
    FloorPlanSerializer,
    FloorPlanStackSerializer,
    FloorPlanTileSerializer,
    SiteMarkerSerializer,
    FloorTileTypeMiniSerializer,
    FloorTileTypeSerializer,
    L2VPNSerializer,
    L2VPNTerminationSerializer,
    TenantGroupSerializer,
    VirtualChassisSerializer,
    StationSerializer,
    ProviderSerializer,
    ProviderMiniSerializer,
    ProviderNetworkSerializer,
    CircuitTypeSerializer,
    CircuitTypeMiniSerializer,
    CircuitSerializer,
    CircuitTerminationSerializer,
    TunnelTerminationSerializer,
    AuxPortSerializer,
    AuxPortTemplateSerializer,
    DeviceBaySerializer,
    DeviceBayTemplateSerializer,
    InventoryItemSerializer,
    InventoryItemTemplateSerializer,
    ModuleBaySerializer,
    ModuleBayTemplateSerializer,
    ModuleInterfaceTemplateSerializer,
    ModulePowerPortTemplateSerializer,
    ModuleFrontPortTemplateSerializer,
    ModuleRearPortTemplateSerializer,
    ModuleSerializer,
    ModuleTypeMiniSerializer,
    TopologyDefaultViewSerializer,
    TopologyViewSerializer,
    TopologyViewListSerializer,
    TopologyViewSummarySerializer,
    ModuleTypeSerializer,
    ConsolePortSerializer,
    ConsoleServerPortSerializer,
    PowerPortSerializer,
    PowerOutletSerializer,
    InterfaceTemplateSerializer,
    DeviceTypeServiceSerializer,
    ConsolePortTemplateSerializer,
    ConsoleServerPortTemplateSerializer,
    PowerPortTemplateSerializer,
    PowerOutletTemplateSerializer,
    RearPortTemplateSerializer,
    FrontPortTemplateSerializer,
    WirelessLANGroupSerializer,
    WirelessLANGroupMiniSerializer,
    WirelessLANSerializer,
    TunnelGroupSerializer,
    TunnelGroupMiniSerializer,
    IPSecProfileSerializer,
    IPSecProfileMiniSerializer,
    TunnelSerializer,
    RegionSerializer,
    RegionMiniSerializer,
    LocationSerializer,
    LocationPickerSerializer,
    LocationTypeMiniSerializer,
    LocationTypeSerializer,
    AreaTypeMiniSerializer,
    AreaTypeSerializer,
    BuildingMaterialMiniSerializer,
    BuildingMaterialSerializer,
    building_material_ref,
    SensitivityLabelMiniSerializer,
    SensitivityLabelSerializer,
    RoomSerializer,
    RoomMiniSerializer,
    ConfigContextSerializer,
    ConfigBundleSerializer,
    ExportTemplateSerializer,
    LabelTemplateSerializer,
    DocumentSerializer,
    DocumentCategorySerializer,
    PowerPanelSerializer,
    CoolingComponentMiniSerializer,
    CoolingFeedMiniSerializer,
    CoolingFeedSerializer,
    CoolingIntakeSerializer,
    CoolingIntakeTemplateSerializer,
    CoolingOutflowSerializer,
    CoolingOutflowTemplateSerializer,
    CoolingSourceMiniSerializer,
    CoolingSourceSerializer,
    PowerPanelMiniSerializer,
    PortReservationSerializer,
    PowerFeedSerializer,
    ClusterGroupSerializer,
    ClusterGroupMiniSerializer,
    VirtualMachineGroupSerializer,
    VirtualMachineGroupMiniSerializer,
    ClusterSerializer,
    ClusterTypeSerializer,
    VirtualSwitchSerializer,
    ClusterTypeMiniSerializer,
    VirtualMachineSerializer,
    VirtualMachineMiniSerializer,
    VMInterfaceSerializer,
    VirtualDiskSerializer,
    MACAddressSerializer,
    CabinetMiniSerializer,
    CabinetRoleMiniSerializer,
    CabinetRoleSerializer,
    CabinetSerializer,
    CabinetTypeMiniSerializer,
    CabinetTypeSerializer,
    RackMoveSerializer,
    RackSerializer,
    RackRoleSerializer,
    RackRoleMiniSerializer,
    RackTypeSerializer,
    RackTypeMiniSerializer,
    RackTypeAccessorySerializer,
    DeviceRoleSerializer,
    PlatformGroupMiniSerializer,
    PlatformGroupSerializer,
    NATRuleSerializer,
    ServiceSerializer,
    ServiceTemplateSerializer,
    IPRangeSerializer,
    AggregateSerializer,
    ASNSerializer,
    RIRSerializer,
    RIRMiniSerializer,
    VLANGroupSerializer,
    VLANGroupMiniSerializer,
    FHRPGroupSerializer,
    FHRPGroupAssignmentSerializer,
    ContactSerializer,
    ContactMiniSerializer,
    ContactGroupSerializer,
    ContactGroupMiniSerializer,
    ContactRoleSerializer,
    ContactRoleMiniSerializer,
    ContactAssignmentSerializer,
    CustomFieldSerializer,
    CustomFieldGroupSerializer,
    DevicePaletteSerializer,
    DevicePickerSerializer,
    DeviceVcPickerSerializer,
    DeviceSerializer,
    DeviceTypeMiniSerializer,
    DeviceTypeSerializer,
    FrontPortSerializer,
    ManufacturerMiniSerializer,
    ManufacturerSerializer,
    InterfacePickerSerializer,
    RearPortSerializer,
    IPAddressSerializer,
    IPRolePickerSerializer,
    IPRoleSerializer,
    PrefixRolePickerSerializer,
    PrefixRoleSerializer,
    ZonePickerSerializer,
    ZoneSerializer,
    StatusPickerSerializer,
    StatusSerializer,
    InterfaceSerializer,
    PrefixSerializer,
    RouteTargetPickerSerializer,
    RouteTargetSerializer,
    SitePickerSerializer,
    SiteSerializer,
    TagManageSerializer,
    TagPickerSerializer,
    TenantPickerSerializer,
    TenantSerializer,
    VLANPickerSerializer,
    VLANSerializer,
    VRFPickerSerializer,
    VRFSerializer,
)
from .address_actions import AddressActionsMixin
from .dependency_actions import DeviceDependencyActionsMixin
from .visible_ips import assigned_ips_prefetch, forget_visible, outside_ip_prefetch
from .vlan_bulk import check_vlan_moves, resolve_fenced, resolve_group


def _bulk_field_updates(fields: dict, allowed: tuple[str, ...]) -> dict:
    """The ``fields`` of a bespoke bulk update, narrowed to what the endpoint
    writes. The tag keys ride alongside; anything else is a 400, never a
    silent no-op that reports every matched row as updated (#209) - the
    contract ComponentBulkMixin already keeps."""
    unknown = sorted(
        k for k in fields if k not in allowed and k not in ("add_tag_ids", "remove_tag_ids")
    )
    if unknown:
        raise ValidationError({"fields": f"Unknown field(s): {', '.join(unknown)}."})
    return {k: fields[k] for k in allowed if k in fields}


_ICON_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _marker_updates(fields: dict, keys: tuple[str, ...]) -> dict:
    """``color`` / ``icon`` of a bulk update, checked as the edit forms check
    them: a bulk write goes straight to the database (#183)."""
    from core.models import validate_hex_color

    out = {}
    if "color" in keys and "color" in fields:
        color = (fields["color"] or "").strip().lower()
        if color:
            try:
                validate_hex_color(color)
            except DjangoValidationError:
                raise ValidationError({"color": "A color like #10b981."}) from None
        out["color"] = color
    if "icon" in keys and "icon" in fields:
        icon = (fields["icon"] or "").strip()
        if icon and (len(icon) > 48 or not _ICON_NAME.match(icon)):
            raise ValidationError({"icon": "An icon name like building-2."})
        out["icon"] = icon
    return out


# Bulk rename patterns: longest accepted, and the per-name match deadline.
_RENAME_PATTERN_MAX = 256


_count_of = detail_counts.count_of


def annotate_dhcp(qs):
    """Add the flags the IPAddress serializer's ``dhcp`` field reads, so every
    surface that lists IPs marks DHCP state consistently: a reservation, a lease,
    or membership in a scope's pool range (address between start/end). An
    exclusion range carves a hole in the pool - DHCP never hands those out - so
    the serializer checks ``dhcp_excl_n`` before pool membership.

    Each flag is a correlated EXISTS. The joined COUNT(DISTINCT) form this
    replaces grouped every listed address across a dozen DHCP tables before
    paging, which was the dominant cost of the IP list at a few hundred
    thousand rows (#187). Postgres still evaluates the select list for every
    row an OFFSET skips, so a paged list must not carry these: it attaches
    them to the page's rows with ``attach_dhcp_flags`` instead (#372). The
    ``inet`` columns compare directly. Imported lazily: ``integrations``
    imports from ``api``."""
    from django.db.models import Exists

    from integrations.models import DhcpExclusion, DhcpLease, DhcpReservation, DhcpScope

    addr = OuterRef("ip_address")
    return qs.annotate(
        dhcp_resv_n=Exists(DhcpReservation.objects.filter(ip_address=OuterRef("pk"))),
        dhcp_lease_n=Exists(DhcpLease.objects.filter(ip_address=OuterRef("pk"))),
        dhcp_pool_n=Exists(
            DhcpScope.objects.filter(
                prefix=OuterRef("prefix_id"), start_range__lte=addr, end_range__gte=addr
            )
        ),
        dhcp_excl_n=Exists(
            DhcpExclusion.objects.filter(
                scope__prefix=OuterRef("prefix_id"),
                start_address__lte=addr,
                end_address__gte=addr,
            )
        ),
    )


_DHCP_FLAGS = ("dhcp_resv_n", "dhcp_lease_n", "dhcp_pool_n", "dhcp_excl_n")


def attach_dhcp_flags(rows):
    """Set ``annotate_dhcp``'s flags on already-fetched IP rows: one query
    over the rows' ids, whatever the page's depth (#372)."""
    rows = list(rows)
    if not rows:
        return rows
    flags = {
        pk: vals
        for pk, *vals in annotate_dhcp(
            IPAddress.objects.filter(pk__in=[r.pk for r in rows]).order_by()
        ).values_list("pk", *_DHCP_FLAGS)
    }
    for row in rows:
        for name, value in zip(_DHCP_FLAGS, flags.get(row.pk, (False,) * 4), strict=True):
            setattr(row, name, value)
    return rows


def _apply_lifecycle_filter(qs, value: str):
    """``?lifecycle=`` buckets for LifecycleMixin models. Buckets are
    exclusive and mirror ``lifecycle_state``: eol · security_ended · eos ·
    supported (dates set, none passed) · none (no dates at all)."""
    from django.utils import timezone

    today = timezone.localdate()
    no_dates = dict(
        release_date__isnull=True, end_of_sale__isnull=True,
        end_of_security_updates__isnull=True, end_of_support__isnull=True,
    )
    if value == "eol":
        return qs.filter(end_of_support__lte=today)
    if value == "security_ended":
        return (qs.filter(end_of_security_updates__lte=today)
                .exclude(end_of_support__lte=today))
    if value == "eos":
        return (qs.filter(end_of_sale__lte=today)
                .exclude(end_of_support__lte=today)
                .exclude(end_of_security_updates__lte=today))
    if value == "supported":
        return (qs.exclude(**no_dates)
                .exclude(end_of_sale__lte=today)
                .exclude(end_of_security_updates__lte=today)
                .exclude(end_of_support__lte=today))
    if value == "none":
        return qs.filter(**no_dates)
    return qs


def _within_prefix(request, pk):
    """The prefix ``?within=`` names, when the reader may view it in the
    active tenant and its CIDR parses; else None."""
    from auth_api import rbac

    tenant = _get_active_tenant(request)
    if tenant is None:
        return None
    try:
        qs = Prefix.objects.filter(tenant=tenant, pk=pk)
        holder = rbac.restrict_queryset(qs, request.user, tenant, "prefix", "view").first()
    except (ValueError, DjangoValidationError):
        return None
    if holder is None or holder.network is None:
        return None
    return holder


def _apply_custom_field_scope(request, qs, model_slug: str):
    field_id = request.query_params.get("custom_field") or request.query_params.get("cf")
    if not field_id:
        return qs
    # The field must be the active tenant's own: another tenant's id neither
    # applies its scope here nor reveals, by a different answer, that it
    # exists (#192). A miss and a foreign id look the same - an empty list.
    from django.core.exceptions import ValidationError

    tenant = _get_active_tenant(request)
    field = None
    if tenant is not None:
        try:
            field = CustomField.objects.filter(pk=field_id, tenant=tenant).first()
        except (ValueError, ValidationError):
            field = None
    if field is None:
        return qs.none()
    from customization.scopes import apply_scope_to_queryset

    return apply_scope_to_queryset(qs, model_slug, field.scope_rules or {})
from .views import (
    _build_space_map,
    _get_active_tenant,
    _next_available_ips,
    _space_map_next_row,
    _space_map_plain,
    _subnet_details,
    reparent_ips_out_of_batch,
)



# Human/natural name ordering ("disk2" before "disk10") - backed by the
# `natural_sort` ICU collation (migration 0099). Used wherever a list orders
# by a user-visible name; `natural()` does the same for any other field.
NATURAL_NAME = natural("name")

# ?software_target= on the device and VM lists (#395).
SOFTWARE_TARGET_PARAMETER = OpenApiParameter(
    name="software_target",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.QUERY,
    enum=["on", "off", "unknown"],
    description=(
        "Software version against the version it should run: `on` (equal), "
        "`off` (differs), `unknown` (no version recorded, or no target)."
    ),
)

# ?software_version= / ?software_version_source= on the device and VM lists (#451).
SOFTWARE_VERSION_PARAMETERS = [
    OpenApiParameter(
        name="software_version",
        type=OpenApiTypes.STR,
        location=OpenApiParameter.QUERY,
        description="The running software version, exactly.",
    ),
    OpenApiParameter(
        name="software_version_source",
        type=OpenApiTypes.STR,
        location=OpenApiParameter.QUERY,
        enum=["manual", "snmp", "virtualization", "oxidized", "discovery", "catalyst",
              "import", "none"],
        description="Where the software version came from; `none` for no source.",
    ),
]

# A device's map and the traces: the topology map's opt-in enrichments.
MAP_INCLUDE_PARAMETER = OpenApiParameter(
    name="include",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.QUERY,
    description=(
        "Comma-separated opt-in enrichment of the device graph, as on "
        "`/api/topology/`: `card`, `link_ips`. Unknown tokens are ignored. "
        "Adds `meta` to the graph."
    ),
)


def _visible_n(view, rel_name: str):
    """A catalog list's count of its ``rel_name`` rows, narrowed to the ones
    the reader may view - the rows the linked list shows them (#438)."""
    return related_count_expr(view.request, view.queryset.model, rel_name)


def _all_n(model, rel_name: str):
    """A list's count of every ``rel_name`` row of each object, as one
    correlated subquery instead of a COUNT per row (#444). For the counts
    that were never narrowed to the reader's view."""
    return related_count_expr(None, model, rel_name)


class StandardPagination(StandardResultsSetPagination):
    """The project's list pagination (api/pagination.py): settings.API_PAGE_SIZE
    rows by default, ?page_size= up to settings.API_MAX_PAGE_SIZE (#447)."""


class TenantScopedReadViewSet(RBACViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only base - filters by active tenant. Anonymous → empty."""

    permission_classes = [permissions.IsAuthenticated]
    pagination_class = StandardPagination
    tenant_field = "tenant"

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        if not self.tenant_field:
            qs = self.queryset
        else:
            qs = self.queryset.filter(**{self.tenant_field: tenant})
        return restrict_for_view(self, qs)


class TenantScopedViewSet(EditVersionMixin, RBACViewSetMixin, viewsets.ModelViewSet):
    """Read+write base.

    Same tenant filter on the queryset as the read-only base, plus a
    ``perform_create`` that stamps the active tenant onto the new row.
    Write endpoints reject anonymous calls and refuse to touch rows from
    a different tenant (defence-in-depth - the queryset filter already
    hides them, but a hand-crafted PATCH could try).

    RBAC: action grants are checked by ``RBACObjectPermission`` (via the
    mixin) and row constraints applied in ``get_queryset`` below.
    """

    permission_classes = [permissions.IsAuthenticated]
    pagination_class = StandardPagination
    tenant_field = "tenant"

    def _tenant_or_403(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            raise PermissionDenied("No active tenant selected.")
        return tenant

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        if not self.tenant_field:
            qs = self.queryset
        else:
            qs = self.queryset.filter(**{self.tenant_field: tenant})
        qs = self._numid_filter(qs)
        return restrict_for_view(self, qs)

    def _numid_filter(self, qs):
        """``?numid=<n>`` on any list of a numbered type - the number printed
        on a label - instead of an ignored parameter and the whole list."""
        if not self.request:
            return qs
        raw = self.request.query_params.get("numid")
        if raw is None or not any(f.name == "numid" for f in qs.model._meta.fields):
            return qs
        if not raw.strip().isdecimal():
            raise ValidationError({"numid": "A whole number."})
        return qs.filter(numid=int(raw))

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        kwargs = {self.tenant_field: tenant} if self.tenant_field else {}
        kwargs.update(self._site_default_kwargs(serializer))
        serializer.save(**kwargs)

    def retrieve(self, request, *args, **kwargs):
        """With ``local_elsewhere`` when the row names catalog entries local to
        another site: ``{"role_id": {id, name, site}}`` (api.local_use)."""
        response = super().retrieve(request, *args, **kwargs)
        self._add_local_elsewhere(request, response)
        return response

    def _add_local_elsewhere(self, request, response) -> None:
        from . import local_use

        model = self.queryset.model
        pk = response.data.get("id") if isinstance(response.data, dict) else None
        tenant = _get_active_tenant(request)
        if pk is None or local_use.uses_of(model) is None or not local_use.applies(tenant):
            return
        fks = [f for f, _cat in local_use.uses_of(model).fks]
        obj = model._default_manager.select_related(*fks).filter(pk=pk).first()
        found = local_use.held(obj, request.user, tenant) if obj is not None else {}
        if found:
            response.data["local_elsewhere"] = found

    def _check_bulk_local(self, rows, updates, add_tag_ids=()) -> None:
        """A bulk edit keeps each row to entries its site may use, as the
        single edit does. ``rows`` as they are before the write."""
        from .local_use import check_bulk

        check_bulk(rows, updates, self.request, add_tag_ids=add_tag_ids)

    def _site_default_kwargs(self, serializer, field_name="site") -> dict:
        """Under enhanced site separation, default a *missing* direct ``site``
        (or a catalog's ``owning_site``) to a single-site user's own site - so
        local IT's creates just work instead of 403ing on the post-save guard
        (an omitted site would land NULL, which site-scoped users may never
        write). Multi-site users still pick; an explicit value (even null) in
        the payload is never overridden; flag OFF is a strict no-op. Also
        covers IPAddress: the stamped site is the creator's, matching what
        prefix auto-assign would derive.
        """
        from core.effective_settings import separation_enabled

        model = self.queryset.model
        field = next(
            (f for f in model._meta.fields
             if f.name == field_name and f.is_relation),
            None,
        )
        if field is None or field_name in getattr(serializer, "validated_data", {}):
            return {}
        user = getattr(self.request, "user", None)
        if user is None or not user.is_authenticated or user.is_superuser:
            return {}
        tenant = _get_active_tenant(self.request)
        if tenant is None or not separation_enabled(tenant):
            return {}
        if not hasattr(self.request, "_rbac_editable_sites"):
            from auth_api import rbac

            self.request._rbac_editable_sites = rbac.editable_sites(user, tenant)
        editable = self.request._rbac_editable_sites
        if not isinstance(editable, set) or len(editable) != 1:
            return {}
        site = Site.objects.filter(tenant=tenant, pk=next(iter(editable))).first()
        return {field_name: site} if site else {}

    # ── Site-scope write enforcement ────────────────────────────────────────
    # The queryset filter scopes *reads* (and so edit/delete of existing rows).
    # Create/move need their own guard: a site-scoped editor must not place or
    # re-parent an object into a site outside their scope. We wrap create/update
    # (the entry points subclasses don't override - many override perform_create)
    # and re-check the *saved* object against the same restrict_queryset logic,
    # inside a transaction so a violation rolls back. Reusing restrict_queryset
    # means it also covers IPs (site is derived in save) and indirect paths.
    def create(self, request, *args, **kwargs):
        with transaction.atomic():
            response = super().create(request, *args, **kwargs)
            self._assert_write_in_site_scope(response, "add")
        return response

    def update(self, request, *args, **kwargs):
        with transaction.atomic():
            response = super().update(request, *args, **kwargs)
            self._assert_write_in_site_scope(response, "change")
        return response

    def _assert_write_in_site_scope(self, response, action):
        from auth_api import rbac
        from auth_api.drf import _object_type

        user = getattr(self.request, "user", None)
        if user is None or not user.is_authenticated or user.is_superuser:
            return
        tenant = _get_active_tenant(self.request)
        slug = _object_type(self)
        if slug is None:
            return
        pk = (response.data or {}).get("id") if hasattr(response, "data") else None
        if pk is None:
            return
        base = self.queryset.model._default_manager.filter(pk=pk)
        if not rbac.restrict_queryset(base, user, tenant, slug, action).exists():
            raise PermissionDenied(
                "The created or updated object is outside your permission scope."
            )

    def _assert_bulk_write_in_site_scope(self, pks, action="change"):
        """Set-based mirror of ``_assert_write_in_site_scope`` for the bulk
        endpoints, which mutate via ``qs.update(...)`` and so skip the
        create/update wrappers. The *selection* is already scoped by
        ``get_queryset``; this re-checks the rows **after** the update so a
        site-scoped user can't move their own objects into a foreign site
        (e.g. ``fields.site_id``). Call inside the caller's transaction -
        a violation rolls the whole bulk write back.
        """
        from auth_api import rbac
        from auth_api.drf import _object_type

        user = getattr(self.request, "user", None)
        if user is None or not user.is_authenticated or user.is_superuser:
            return
        tenant = _get_active_tenant(self.request)
        slug = _object_type(self)
        if slug is None:
            return
        pks = {getattr(p, "pk", p) for p in pks}
        if not pks:
            return
        base = self.queryset.model._default_manager.filter(pk__in=pks)
        if rbac.restrict_queryset(base, user, tenant, slug, action).count() != len(pks):
            raise PermissionDenied(
                "This update would move objects outside your permission scope."
            )


def usable_at_filter(request, qs):
    """``?usable_at=<site id>``: the entries a row at that site may use -
    global ones and that site's local ones. What a form's picker offers for
    an object at a site; a filter, never wider than the reader's grants."""
    raw = request.query_params.get("usable_at") if request is not None else None
    if not raw:
        return qs
    try:
        site_pk = uuid.UUID(str(raw))
    except ValueError:
        raise ValidationError({"usable_at": "A site id."}) from None
    return qs.filter(Q(owning_site__isnull=True) | Q(owning_site_id=site_pk))


class CatalogLocalityMixin:
    """Local/global behavior for catalog viewsets (enhanced site separation).

    Creates by a single-site user default ``owning_site`` to their site (the
    post-save guard would otherwise refuse the NULL they can't write).
    ``POST /<id>/promote/`` clears ``owning_site`` (→ global);
    ``POST /<id>/assign-site/ {site_id}`` re-homes an entry. Both are
    HQ-only: they require a change grant that is NOT limited to sites.
    With separation off, catalog locality is inert (site_path_for returns
    None) but the actions still work for admins pre-staging locality.
    """

    def get_queryset(self):
        # Every row names its owning site; join it rather than fetch it per
        # row of a site-local catalog (#444).
        return usable_at_filter(self.request, super().get_queryset().select_related("owning_site"))

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        kwargs = {self.tenant_field: tenant} if self.tenant_field else {}
        kwargs.update(self._site_default_kwargs(serializer, field_name="owning_site"))
        serializer.save(**kwargs)

    def _require_unscoped_change(self, request):
        from auth_api import rbac
        from auth_api.drf import _object_type

        user = request.user
        if user.is_superuser:
            return
        tenant = _get_active_tenant(request)
        slug = _object_type(self)
        # site_scope: None = unrestricted; set()/{ids} = ungranted or scoped.
        if rbac.site_scope(user, tenant, slug, "change") is not None:
            raise PermissionDenied(
                "Changing an entry's locality (local ↔ global) requires a "
                "tenant-wide change grant."
            )

    def _guard_locality_change(self, obj):
        """The rules update and destroy apply, for promote and assign-site:
        the viewset's own guard (a legacy global tag is a superuser's), and
        the entry must belong to the active tenant. A row the queryset shows
        for reading only - one shared by every tenant - is not one tenant's
        to re-home."""
        guard = getattr(self, "_guard_legacy", None)
        if guard is not None:
            guard(obj)
        tenant = _get_active_tenant(self.request)
        owner = getattr(obj, "tenant_id", None)
        if self.request.user.is_superuser:
            return
        if tenant is None or owner != tenant.pk:
            raise PermissionDenied("This entry does not belong to the active tenant.")

    @action(detail=True, methods=["post"], url_path="promote")
    def promote(self, request, pk=None):
        """Make a site-local catalog entry global (owning_site → NULL)."""
        self._require_unscoped_change(request)
        obj = self.get_object()
        self._guard_locality_change(obj)
        self._refuse_wrong_names(obj, None)
        self.check_locality_change(obj, None)
        obj.owning_site = None
        obj.save()
        return Response(self.get_serializer(obj).data)

    def _refuse_wrong_names(self, obj, site) -> None:
        """An entry goes where what it names itself is usable: a platform
        made global can't keep a manufacturer local to one site."""
        from . import local_use

        tenant = _get_active_tenant(self.request)
        if local_use.applies(tenant):
            said = local_use.names_elsewhere(obj, site, self.request.user, tenant)
            if said:
                raise ValidationError({"site_id": said})

    @extend_schema(
        parameters=[OpenApiParameter("site", OpenApiTypes.UUID, required=True)],
        responses=OpenApiTypes.OBJECT,
        summary="Who uses this entry at other sites than one",
    )
    @action(detail=True, methods=["get"], url_path="used-elsewhere")
    def used_elsewhere(self, request, pk=None):
        """What stands in the way of making this entry local to ``site``:
        ``{total, hidden, sites: [{id, name, uses: [{type, count}]}]}``. Counts
        only what the reader may view; ``hidden`` says there is more."""
        from . import local_use

        obj = self.get_object()
        site = self._site_of_entry(obj, request.query_params.get("site"), "site")
        return Response(local_use.used_elsewhere(
            obj, site, request.user, _get_active_tenant(request)))

    def _site_of_entry(self, obj, site_id, key):
        """A site of the entry's own tenant, or a field error."""
        tenant = _get_active_tenant(self.request)
        try:
            site = Site.objects.filter(
                pk=site_id, tenant=tenant, tenant_id=getattr(obj, "tenant_id", None)
            ).first()
        except (ValueError, DjangoValidationError):
            site = None
        if site is None:
            raise ValidationError({key: "Not a site of this entry's tenant."})
        return site

    def check_locality_change(self, obj, site) -> None:
        """Hook run before promote (``site`` None) or assign-site moves
        ``obj``: raise ``ValidationError`` to refuse, or adjust ``obj``.
        Default: nothing."""

    @action(detail=True, methods=["post"], url_path="assign-site")
    def assign_site(self, request, pk=None):
        """Re-home a catalog entry to a site (global → local, or move). The
        site must be one of the entry's own tenant, and nothing at another
        site may be using it: a 400 then says who does (``used_elsewhere``)."""
        from . import local_use

        self._require_unscoped_change(request)
        obj = self.get_object()
        self._guard_locality_change(obj)
        site_id = (request.data or {}).get("site_id")
        site = self._site_of_entry(obj, site_id, "site_id") if site_id else None
        tenant = _get_active_tenant(request)
        if site is not None and local_use.applies(tenant):
            used = local_use.used_elsewhere(obj, site, request.user, tenant)
            said = local_use.elsewhere_message(obj, used)
            if said:
                return Response({"site_id": [said], "used_elsewhere": used},
                                status=drf_status.HTTP_400_BAD_REQUEST)
        self._refuse_wrong_names(obj, site)
        self.check_locality_change(obj, site)
        obj.owning_site = site
        obj.save()
        return Response(self.get_serializer(obj).data)


def _is_module_ownership(field) -> bool:
    """A component's link to the installed module that stamped it, or to the
    module template it came from - set by install only, never copied."""
    return field.is_relation and field.related_model in (
        Module, ModuleInterfaceTemplate, ModulePowerPortTemplate,
        ModuleRearPortTemplate, ModuleFrontPortTemplate,
    )


class ComponentBulkMixin(BulkUpdateMixin):
    """``bulk-update`` + ``bulk-delete`` + ``bulk-rename`` + ``bulk-clone``
    for component viewsets (interfaces, ports, VM interfaces, device-type
    component templates).

    ``bulk-update`` comes from :class:`BulkUpdateMixin` and takes the
    allow-list on :class:`FieldWriteAllowList`.

    POST ``bulk-delete`` {ids: [...]} - same scoping; audited.
    """

    # The FK column that scopes name-uniqueness for rename/clone, e.g.
    # "device_type_id" (templates) or "device_id" (device components). None
    # skips the pre-check and relies on the DB constraint.
    bulk_name_scope_field: str | None = None
    rbac_action_map = {
        "bulk_update": "change", "bulk_delete": "delete",
        "bulk_rename": "change", "bulk_clone": "add",
    }

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = self._bulk_ids(request)
        with transaction.atomic():
            _qs = self.get_queryset().filter(pk__in=ids)
            _rows = list(_qs)
            # The selected rows only: delete() counts every row it took
            # along (check results, history), which read as thousands.
            _, by_model = _qs.delete()
            deleted = by_model.get(_qs.model._meta.label, 0)
            log_bulk_delete(_rows)
        return Response({"deleted": deleted}, status=drf_status.HTTP_200_OK)

    def _rename_fn(self, request):
        """Build a name→name transform from {find, replace, use_regex}.

        A user pattern is bounded in length and runs under a deadline
        (:mod:`danbyte_checks.patterns`, #202)."""
        find = request.data.get("find") or ""
        replace = request.data.get("replace")
        replace = "" if replace is None else str(replace)
        use_regex = bool(request.data.get("use_regex"))
        if not find:
            return None, replace, use_regex
        if use_regex:
            if len(find) > _RENAME_PATTERN_MAX:
                raise ValidationError({"find": f"Pattern longer than {_RENAME_PATTERN_MAX} characters."})
            try:
                pat = patterns.compile(find)
            except patterns.PatternError as e:
                raise ValidationError({"find": f"Invalid regex: {e}"})

            def sub(s: str) -> str:
                try:
                    return pat.sub(replace, s)
                except patterns.SlowPattern as e:
                    raise ValidationError({"find": str(e)}) from None
                except patterns.PatternError as e:
                    raise ValidationError({"replace": f"Invalid replacement: {e}"}) from None

            return sub, replace, use_regex
        return (lambda s: s.replace(find, replace)), replace, use_regex

    @action(detail=False, methods=["post"], url_path="bulk-rename")
    def bulk_rename(self, request):
        """POST {ids, find, replace, use_regex?} → find/replace rename in place.

        Two-pass (temp names first) so a shift/swap can't hit a transient unique
        collision mid-batch. Rejects names that would collide with a row outside
        the batch, exceed the length limit, or go empty.
        """
        ids = self._bulk_ids(request)
        fn, _replace, _rx = self._rename_fn(request)
        if fn is None:
            raise ValidationError({"find": "Provide text (or a pattern) to find."})
        model = self.get_queryset().model
        scope = self.bulk_name_scope_field
        maxlen = model._meta.get_field("name").max_length or 255
        rows = list(self.get_queryset().filter(pk__in=ids))

        plan = []  # (row, new_name) - only rows whose name actually changes
        for r in rows:
            new = fn(r.name)
            if not new:
                raise ValidationError({"name": f"Renaming '{r.name}' leaves an empty name."})
            if len(new) > maxlen:
                raise ValidationError({"name": f"'{new}' exceeds {maxlen} characters."})
            if new != r.name:
                plan.append((r, new))
        if not plan:
            return Response({"renamed": 0}, status=drf_status.HTTP_200_OK)

        # Two clones/renames can't land on the same (scope, name).
        seen: set = set()
        for r, new in plan:
            key = (getattr(r, scope) if scope else None, new)
            if key in seen:
                raise ValidationError({"name": f"Two rows would both be named '{new}'."})
            seen.add(key)
        # …nor collide with a row that ISN'T being renamed.
        plan_ids = {r.pk for r, _ in plan}
        for r, new in plan:
            filt = {"name": new}
            if scope:
                filt[scope] = getattr(r, scope)
            # The caller's own rows, not the bare manager: a name that only
            # exists in another tenant is neither a collision nor a fact to
            # reveal (#204).
            if self.get_queryset().filter(**filt).exclude(pk__in=plan_ids).exists():
                raise ValidationError({"name": f"'{new}' already exists here."})

        olds = {r.pk: r.name for r, _ in plan}
        with transaction.atomic():
            for r, _new in plan:
                model.objects.filter(pk=r.pk).update(name=f"__rn_{r.pk}")
            for r, new in plan:
                model.objects.filter(pk=r.pk).update(name=new)
                r.name = new
            log_bulk_update([r for r, _ in plan], {"name": "renamed"})
            self._assert_bulk_write_in_site_scope(list(plan_ids), action="change")
            self._after_bulk_rename([(r, olds[r.pk], new) for r, new in plan])
        return Response({"renamed": len(plan)}, status=drf_status.HTTP_200_OK)

    def _after_bulk_rename(self, renames) -> None:
        """Hook for side effects a plain ``update(name=...)`` skips.
        ``renames`` is ``[(row, old_name, new_name)]``."""

    @action(detail=False, methods=["post"], url_path="bulk-clone")
    def bulk_clone(self, request):
        """POST {ids, find?, replace?, use_regex?} → duplicate each selected row.

        A find/replace (optional) renames the clones so they don't collide; with
        no find, clones get a ' copy' suffix. Every clone name must be unique in
        its scope - otherwise 400 with guidance to add a find/replace.
        """
        ids = self._bulk_ids(request)
        fn, _replace, _rx = self._rename_fn(request)
        model = self.get_queryset().model
        scope = self.bulk_name_scope_field
        maxlen = model._meta.get_field("name").max_length or 255
        rows = list(self.get_queryset().filter(pk__in=ids))

        def clone_name(name: str) -> str:
            return fn(name) if fn else f"{name} copy"

        plan = []  # (row, new_name)
        for r in rows:
            nn = clone_name(r.name)
            if not nn or len(nn) > maxlen:
                raise ValidationError({"name": f"Invalid clone name '{nn}'."})
            plan.append((r, nn))

        seen = set()
        for r, nn in plan:
            key = (getattr(r, scope) if scope else None, nn)
            if key in seen:
                raise ValidationError(
                    {"name": f"Two clones would both be named '{nn}' - "
                             "add a find/replace so they differ."}
                )
            seen.add(key)
            filt = {"name": nn}
            if scope:
                filt[scope] = getattr(r, scope)
            if self.get_queryset().filter(**filt).exists():
                raise ValidationError(
                    {"name": f"'{nn}' already exists - use find/replace to give "
                             "the clones new names."}
                )

        # Copy every concrete field except the PK, audit/number columns and
        # module ownership: a copy is the user's own component, not part of
        # the installed module, so it survives the module's removal (#367).
        skip = {"created_at", "updated_at", "numid"}
        copy_fields = [
            f.name for f in model._meta.concrete_fields
            if not f.primary_key and f.name not in skip
            and not _is_module_ownership(f)
        ]
        created = []
        with transaction.atomic():
            for r, nn in plan:
                data = {f: getattr(r, f) for f in copy_fields}
                data["name"] = nn
                obj = model(**data)
                obj.save()  # per-object save → audit CREATE signal fires
                created.append(obj)
            self._assert_bulk_write_in_site_scope(
                [o.pk for o in created], action="add"
            )
        return Response({"created": len(created)}, status=drf_status.HTTP_201_CREATED)


class CloneableMixin:
    """Adds ``GET /<type>/<id>/clone/`` → an initial-values payload for the
    create form, seeded from an existing object.

    Only the fields named in ``clone_fields`` are carried over - an **allowlist**,
    so a newly-added unique/sensitive field is never leaked into a clone by
    accident. The identifying/unique fields (name, address, serial, the human
    ``numid``, …) are deliberately omitted, so the clone can't collide: the user
    supplies the new identifier on the create form and saves through the normal
    create path (all validation + uniqueness run there). Tags and custom-field
    values are copied when the model has them.

    The payload uses the read serializer's field names/shape (nested FK objects),
    so the SPA create form seeds from it exactly as it seeds for edit - just
    without an ``id``, so it POSTs a new object.

    Requires ``view`` on the source (``get_object`` is tenant- and
    row-constraint-scoped); the create itself is separately ``add``-gated.
    """

    #: Read-serializer field names to carry into the clone. Empty → not cloneable.
    clone_fields: tuple[str, ...] = ()

    @action(detail=True, methods=["get"], url_path="clone")
    def clone(self, request, pk=None):
        if not self.clone_fields:
            return Response(
                {"detail": "This object type is not cloneable."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        obj = self.get_object()
        data = self.get_serializer(obj).data
        payload = {k: data[k] for k in self.clone_fields if k in data}
        # Tags + custom-field values are non-identifying user data - always carry
        # them when present (matches the "copy everything but the identity").
        for extra in ("tags", "custom_fields"):
            if extra in data and extra not in payload:
                payload[extra] = data[extra]
        return Response({"initial": payload})


class ImageAttachmentMixin:
    """Adds image attachments to any tenant-scoped detail viewset.

    Mix it into a viewset and its objects gain an ``images`` nested endpoint:

        GET    /api/<parent>/{id}/images/            → list (ordered)
        POST   /api/<parent>/{id}/images/            → upload (multipart)
        PATCH  /api/<parent>/{id}/images/{image_id}/ → rename / reorder
        DELETE /api/<parent>/{id}/images/{image_id}/ → remove

    Reads map to "view <parent>", writes to "change <parent>" (a custom @action
    that mutates → change, via the RBAC drf helper), so no separate image
    resource/permission is needed. Attachments are scoped to the parent object
    by (content_type, object_id) and inherit the parent's tenant."""

    @action(detail=True, methods=["get", "post"], url_path="images",
            parser_classes=[MultiPartParser, FormParser])
    def images(self, request, pk=None):
        from django.contrib.contenttypes.models import ContentType

        from .models import ImageAttachment
        from .serializers import ImageAttachmentSerializer

        obj = self.get_object()
        ct = ContentType.objects.get_for_model(obj)
        if request.method == "POST":
            upload = request.FILES.get("image")
            if upload is None:
                return Response({"detail": "No image file provided."},
                                status=drf_status.HTTP_400_BAD_REQUEST)
            from .images import downscale_image

            upload = downscale_image(upload)
            img = ImageAttachment.objects.create(
                tenant=obj.tenant,
                content_type=ct,
                object_id=obj.pk,
                image=upload,
                name=request.data.get("name", ""),
                sort_order=request.data.get("sort_order") or 0,
            )
            return Response(
                ImageAttachmentSerializer(img, context={"request": request}).data,
                status=drf_status.HTTP_201_CREATED,
            )
        qs = ImageAttachment.objects.filter(content_type=ct, object_id=obj.pk)
        return Response({
            "count": qs.count(),
            "results": ImageAttachmentSerializer(
                qs, many=True, context={"request": request}
            ).data,
        })

    @action(detail=True, methods=["patch", "delete"],
            url_path="images/(?P<image_id>[^/.]+)")
    def image_detail(self, request, pk=None, image_id=None):
        from django.contrib.contenttypes.models import ContentType

        from .models import ImageAttachment
        from .serializers import ImageAttachmentSerializer

        obj = self.get_object()
        ct = ContentType.objects.get_for_model(obj)
        img = ImageAttachment.objects.filter(
            content_type=ct, object_id=obj.pk, pk=image_id
        ).first()
        if img is None:
            return Response({"detail": "Image not found."},
                            status=drf_status.HTTP_404_NOT_FOUND)
        if request.method == "DELETE":
            img.image.delete(save=False)
            img.delete()
            return Response(status=drf_status.HTTP_204_NO_CONTENT)
        ser = ImageAttachmentSerializer(
            img, data=request.data, partial=True, context={"request": request}
        )
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)


def _tag_params_filter(qs, params):
    """``?tag=<slug>`` and ``?tag_id=<id>``, each repeatable: the rows that
    carry every tag named (AND, as the device list reads ``tag``). An id
    that is not a number is a 400."""
    from rest_framework.exceptions import ValidationError as _VE

    slugs = [t for t in params.getlist("tag") if t]
    ids = [t for t in params.getlist("tag_id") if t]
    if any(not i.isdecimal() for i in ids):
        raise _VE({"tag_id": "A tag id is a number."})
    model = qs.model
    for slug in slugs:
        qs = qs.filter(pk__in=model.objects.filter(tags__slug=slug).values("pk"))
    for i in ids:
        qs = qs.filter(pk__in=model.objects.filter(tags__id=int(i)).values("pk"))
    return qs


def _uuid_list(raw: str, name: str) -> list:
    """A comma-separated list of ids, or a 400 on ``name``."""
    try:
        return [uuid.UUID(v.strip()) for v in raw.split(",") if v.strip()]
    except ValueError:
        raise ValidationError({name: "Comma-separated ids."}) from None


def _bulk_check_prefix_roles(qs, updates) -> None:
    """A bulk edit leaves every prefix with a global role or one local to
    its own site, as the single edit does (``Prefix.clean``). A location
    fixes its prefix's site, so a new site that contradicts it is refused."""
    from .models import prefix_role_error

    rows = list(qs.values_list("cidr", "site_id", "location__site_id", "role_id"))
    role_ids = {updates["role_id"]} if "role_id" in updates else {r[3] for r in rows}
    roles = {str(r.pk): r for r in PrefixRole.objects.filter(pk__in=[r for r in role_ids if r])}
    for cidr, site_id, location_site, role_id in rows:
        site_id = str(updates.get("site_id", site_id) or "")
        if "site_id" in updates and location_site and str(location_site) != site_id:
            raise ValidationError({"site_id": f"{cidr}: its location is at another site."})
        role = roles.get(str(updates.get("role_id", role_id)))
        if role is None or role.owning_site_id is None:
            continue
        # A location moved since the prefix was saved: both sites must fit.
        if {site_id, str(location_site or site_id)} != {str(role.owning_site_id)}:
            key = "role_id" if "role_id" in updates else "site_id"
            raise ValidationError({key: f"{cidr}: {prefix_role_error(role, role.tenant_id, None)}"})


def _role_mini(role) -> dict:
    return {"id": str(role.pk), "name": role.name, "color": role.color}


class PrefixViewSet(
    TableListMixin, PrefixSpaceMixin, FieldWriteAllowList, CloneableMixin, TenantScopedViewSet,
):
    working_site_actions = ("tree",)
    # Mirrors what this viewset's own bulk_update action already accepts, so
    # api.editable_fields can describe prefixes without a second list. The
    # bespoke action stays the enforcer; a test asserts the two agree.
    editable_str_fields = ("description",)
    editable_bool_fields = ("auto_gateway",)
    editable_fk_fields = {
        "status_id": Status, "vrf_id": VRF, "site_id": Site, "vlan_id": VLAN,
        "role_id": PrefixRole,
    }
    queryset = (
        Prefix.objects
        .select_related("site", "vlan__zone", "vrf", "location", "role")
        .prefetch_related(TAGS)
        .all()
    )
    serializer_class = PrefixSerializer
    # Server paging, sorting and facets for the list page (#549).
    table_spec = list_specs.PREFIX_TABLE
    rbac_action_map = {
        "bulk_delete": "delete", **object_report.RBAC_ACTIONS,
        **PrefixSpaceMixin.space_rbac_actions, "tree": "view", "site_plan": "view",
    }
    # Clone carries the routing/classification context; the CIDR is the unique
    # identifier and is left blank for the user to fill.
    clone_fields = (
        "status", "site", "vlan", "vrf", "location", "role", "description",
        "auto_discover", "auto_assign_site", "auto_gateway", "monitoring_engine",
    )

    def perform_destroy(self, instance):
        # Addresses on a deleted prefix go back to the prefix that still
        # contains them; only ones nothing covers fall with it.
        from .views import reparent_ips_out_of

        reparent_ips_out_of(instance)
        instance.delete()

    @action(detail=False, methods=["get"], url_path="tree")
    def tree(self, request):
        """One level of the prefix tree, a search in it, or the path to one
        prefix (api.prefix_tree). Built over the prefixes the reader may
        view: the tenant/site/RBAC-scoped queryset without the list's
        per-row annotations."""
        from . import prefix_tree

        qs = TenantScopedViewSet.get_queryset(self)
        p = request.query_params
        if p.get("reveal"):
            return Response(prefix_tree.reveal(qs, p))
        if p.get("q") is not None and p.get("q").strip():
            return Response(prefix_tree.search(qs, p))
        return Response(prefix_tree.children(qs, p))

    @action(detail=False, methods=["get"], url_path="site-plan")
    def site_plan(self, request):
        """A site's address plan (api.address_plan): its top-level blocks,
        their direct children and the unsplit space between them, over the
        prefixes the reader may view."""
        from auth_api import rbac

        from .address_plan import SitePlan

        tenant = self._tenant_or_403()
        raw = request.query_params.get("site")
        if not raw:
            raise ValidationError({"site": "Required."})
        try:
            site = Site.objects.filter(pk=raw, tenant=tenant).first()
        except (ValueError, DjangoValidationError):
            site = None
        qs = TenantScopedViewSet.get_queryset(self)
        # Named only to someone who may view the site or a prefix at it.
        if site is None or not (
            rbac.restrict_queryset(Site.objects.filter(pk=site.pk), request.user, tenant,
                                   "site", "view").exists()
            or qs.filter(site=site).exists()
        ):
            raise NotFound("No such site.")
        return Response(SitePlan(request, tenant, qs, site).build())

    @action(detail=True, methods=["get"], url_path="delete-impact")
    def delete_impact(self, request, pk=None):
        """What deleting this prefix does to the addresses on it: how many
        move to a containing prefix (and which one takes most), how many have
        no container and are removed."""
        from auth_api import rbac

        from .views import reparent_ips_out_of

        prefix = self.get_object()
        out = reparent_ips_out_of(prefix, dry_run=True)
        # The landing prefix is named only when the caller may view it: the
        # counts are of this prefix's own addresses, its container may be
        # another site's (#504).
        if out["parent"] and not self.request.user.is_superuser:
            landing = Prefix.objects.filter(
                tenant_id=prefix.tenant_id, vrf_id=prefix.vrf_id, cidr=out["parent"])
            if not rbac.restrict_queryset(landing, self.request.user, self._tenant_or_403(),
                                          "prefix", "view").exists():
                out["parent"] = None
        return Response(out)

    @action(detail=True, methods=["post"], url_path="renumber")
    def renumber(self, request, pk=None):
        """Move this prefix, everything inside it and the references to it
        into ``new_prefix`` (same family and length, same VRF). ``dry_run``
        (default true) returns the preview; false applies it in one
        transaction. With ``background`` a large one becomes a background run
        (``202``). See api/renumber.py for what moves."""
        from . import renumber as rn
        from . import renumber_runs

        prefix = self.get_object()
        body = request.data or {}
        if "vrf_id" in body:
            raise ValidationError({"vrf_id": "Renumbering stays in the prefix's VRF."})
        raw_dry = body.get("dry_run", True)
        dry_run = raw_dry if isinstance(raw_dry, bool) else str(raw_dry).lower() not in (
            "false", "0", "no")
        tenant = self._tenant_or_403()
        try:
            if dry_run:
                plan = rn.checked_plan(prefix, body.get("new_prefix"), request.user, tenant)
            elif run := renumber_runs.hand_over(request, prefix, body, tenant):
                return run
            else:
                plan = rn.apply_plan(prefix, body.get("new_prefix"), request.user, tenant)
        except rn.RenumberError as exc:
            if exc.status == 403:
                raise PermissionDenied(exc.message) from None
            raise ValidationError({exc.field_name: [exc.message]}) from None
        return Response(rn.describe(plan, dry_run=dry_run, applied=not dry_run,
                                    user=request.user, tenant=tenant))

    @object_report.describe_schema(object_report.PREFIX)
    @object_report.report_schema(object_report.PREFIX)
    @action(detail=False, methods=["get", "post"], url_path="report")
    def report(self, request):
        """A PDF report of these objects (api.object_report); GET says what
        one can hold."""
        return object_report.export(request, object_report.PREFIX)

    @object_report.file_schema(object_report.PREFIX)
    @action(detail=False, methods=["get"], url_name="report-file",
            url_path=r"report/file/(?P<token>[A-Za-z0-9_-]+)")
    def report_file(self, request, token=None):
        return object_report.export_file(request, object_report.PREFIX, token)

    @object_report.job_schema(object_report.PREFIX)
    @action(detail=False, methods=["get"], url_name="report-job",
            url_path=r"report/job/(?P<token>[A-Za-z0-9_-]+)")
    def report_job(self, request, token=None):
        return object_report.job_status(request, object_report.PREFIX, token)

    @object_report.job_file_schema(object_report.PREFIX)
    @action(detail=False, methods=["get"], url_name="report-job-file",
            url_path=r"report/job/(?P<token>[A-Za-z0-9_-]+)/file")
    def report_job_file(self, request, token=None):
        return object_report.job_file(request, object_report.PREFIX, token)

    def create(self, request, *args, **kwargs):
        """A manual create takes the allocation lock (lock_holders) on the
        prefixes holding the new CIDR before it is validated, so it cannot
        race allocate, plan or another create into the same block."""
        import uuid

        from .prefix_space_views import lock_holders, parse_cidr

        body = request.data if isinstance(request.data, dict) else {}
        net = parse_cidr(body.get("cidr"))
        try:
            raw_vrf = body.get("vrf_id")
            vrf_id = uuid.UUID(str(raw_vrf)) if raw_vrf else None
        except (TypeError, ValueError):
            net = None
        tenant = _get_active_tenant(request)
        if net is None or tenant is None:
            return super().create(request, *args, **kwargs)
        with transaction.atomic():
            lock_holders(tenant.pk, vrf_id, net)
            return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        """A PUT or PATCH that moves the prefix (a new CIDR or VRF) takes the
        allocation lock on the prefixes holding where it lands, as a create
        does, before it is validated. Any other edit takes none."""
        import uuid

        from .prefix_space_views import lock_holders, parse_cidr

        body = request.data if isinstance(request.data, dict) else {}
        if "cidr" not in body and "vrf_id" not in body:
            return super().update(request, *args, **kwargs)
        current = self.get_object()
        net = parse_cidr(body["cidr"]) if "cidr" in body else parse_cidr(current.cidr)
        try:
            raw_vrf = body.get("vrf_id") if "vrf_id" in body else current.vrf_id
            vrf_id = uuid.UUID(str(raw_vrf)) if raw_vrf else None
        except (TypeError, ValueError):
            net = None
        moved = net is not None and (
            str(net) != str(parse_cidr(current.cidr)) or vrf_id != current.vrf_id
        )
        if not moved:
            return super().update(request, *args, **kwargs)
        with transaction.atomic():
            lock_holders(current.tenant_id, vrf_id, net)
            return super().update(request, *args, **kwargs)

    def perform_create(self, serializer):
        prefix = serializer.save(
            **{self.tenant_field: self._tenant_or_403()},
            **self._site_default_kwargs(serializer),
        )
        # Site gateway-policy autospawn: register a role=gateway IP at the
        # first/last usable address. Best-effort - never block prefix creation,
        # but a failure is logged rather than silently dropped (#331), and runs
        # in a savepoint so a half-done gateway write cannot leak out.
        try:
            from .views import _autospawn_gateway

            with transaction.atomic():
                _autospawn_gateway(prefix, request=self.request)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger("danbyte.api").exception(
                "gateway autospawn failed for new prefix %s", prefix.pk
            )
        # Re-home the IPs this new subnet most-specifically contains - carving a
        # child out of a parent must move the covered IPs onto it (they'd
        # otherwise stay stranded on the parent). Best-effort: never block the
        # create if re-homing hits a problem.
        try:
            from .views import reparent_ips_into

            reparent_ips_into(prefix)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger("danbyte.api").exception(
                "reparent_ips_into failed for new prefix %s", prefix.pk
            )

    def _assert_write_in_site_scope(self, response, action):
        # Base check: the new/edited prefix's own site must be in scope.
        super()._assert_write_in_site_scope(response, action)
        # Prefix-specific rule for site-scoped users: "don't steal anyone
        # else's space." The new CIDR may either carve *within* their own
        # site's existing prefixes (a sub-allocation), OR be a brand-new range
        # that overlaps NOTHING - a "dark"/non-routed subnet (e.g. a private
        # 192.168.x). What it must never do is overlap a prefix belonging to
        # the shared (site-less) space or another site.
        from auth_api import rbac

        user = getattr(self.request, "user", None)
        if user is None or not user.is_authenticated or user.is_superuser:
            return
        tenant = _get_active_tenant(self.request)
        sites = rbac.site_scope(user, tenant, "prefix", action)
        if sites is None:
            return  # unrestricted → no containment requirement
        pk = (response.data or {}).get("id") if hasattr(response, "data") else None
        p = Prefix.objects.filter(pk=pk).first() if pk else None
        if p is None:
            return
        from django.db.models import BooleanField
        from django.db.models.expressions import RawSQL

        # Carving inside our own sites' space is allowed.
        other = (
            Prefix.objects.filter(tenant=tenant, vrf_id=p.vrf_id)
            .filter(Q(site__isnull=True) | ~Q(site_id__in=sites))
            .exclude(pk=p.pk)
            .annotate(_over=RawSQL('"api_prefix"."cidr"::inet && %s::inet', (p.cidr,),
                                   output_field=BooleanField()))
            .filter(_over=True)
            .values_list("cidr", "site_id").first()
        )
        if other:
            cidr, other_site = other
            where = "another site" if other_site else "the shared space"
            raise PermissionDenied(
                f"Site-scoped access: {p.cidr} overlaps {cidr}, which belongs "
                f"to {where}. You can create a new range that overlaps nothing, "
                "or allocate within your own site's space."
            )
        # Overlaps nothing owned by anyone else → a fresh dark subnet. Allowed;
        # it was stamped to the user's own site on create.

    def get_queryset(self):
        ip_n = Coalesce(
            Subquery(
                IPAddress.objects.filter(prefix_id=OuterRef("pk")).order_by()
                .values("prefix_id").annotate(c=Count("*")).values("c")[:1]
            ),
            0,
        )

        # The DHCP scope count is a correlated subquery like ``ip_n``, not a
        # joined ``Count``: an aggregate turns the list into a GROUP BY over
        # every prefix in the tenant before LIMIT and the paginator's COUNT
        # wraps the same grouping (#337).
        scope_model = Prefix._meta.get_field("dhcp_scopes").related_model
        dhcp_scope_n = Coalesce(
            Subquery(
                scope_model.objects.filter(prefix_id=OuterRef("pk")).order_by()
                .values("prefix_id").annotate(c=Count("*")).values("c")[:1]
            ),
            0,
        )

        # Everything the list renders per row, once per page (#179): the
        # address count and the scope flag; ``status`` joined for the
        # container check in utilisation. The descendant count is batched
        # over the page's rows by the serializer (#337).
        qs = (
            super().get_queryset()
            .select_related("status")
            .annotate(dhcp_scope_n=dhcp_scope_n, ip_n=ip_n)
        )
        # ``ip_n`` is the prefix's fill, every address in it; the IP count
        # links to the addresses the reader may view. A reader whose view the
        # scope narrows gets that count as its own subquery (#448).
        ip_view = view_filter(self.request, IPAddress)
        if ip_view is None or ip_view:
            qs = qs.annotate(
                ip_visible_n=related_count_expr(self.request, Prefix, "ip_addresses")
            )
        if not self.request:
            return qs
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(cidr__icontains=search) | qs.filter(description__icontains=search) | qs.filter(cf_text_q(qs.model, search))
        # ``role`` (comma-separated ids) and ``role__isnull``: the address
        # plan's labels.
        role = self.request.query_params.get("role")
        if role:
            qs = qs.filter(role_id__in=_uuid_list(role, "role"))
        role_null = (self.request.query_params.get("role__isnull") or "").lower()
        if role_null in ("true", "1", "false", "0"):
            qs = qs.filter(role__isnull=role_null in ("true", "1"))
        # Quick filters used by detail-page panes.
        for key, field in (
            ("vlan", "vlan_id"), ("vrf", "vrf_id"),
            ("site", "site_id"), ("location", "location_id"),
        ):
            v = self.request.query_params.get(key)
            if not v:
                continue
            # `?site=X&include_shared=1`: the site's prefixes plus the
            # site-less shared space - what an IP picker for a device at X
            # should offer, since transit and tunnel networks between sites
            # live there (#152).
            if key == "site" and self.request.query_params.get("include_shared"):
                qs = qs.filter(Q(site_id=v) | Q(site__isnull=True))
            elif key == "vrf" and v == "global":
                # The global table (no VRF) - the prefix tree's root.
                qs = qs.filter(vrf__isnull=True)
            else:
                qs = qs.filter(**{field: v})
        qs = _tag_params_filter(qs, self.request.query_params)
        # `contained_in=<cidr>`: only prefixes inside that network - the
        # aggregate page's Prefixes tab (#133). Postgres `<<=` on the stored
        # text cast to inet, same cast the ordering below relies on.
        contained_in = self.request.query_params.get("contained_in")
        if contained_in:
            import ipaddress as _ip

            from django.db.models import BooleanField
            from django.db.models.expressions import RawSQL

            try:
                net = _ip.ip_network(contained_in, strict=False)
            except (TypeError, ValueError):
                return qs.none()
            qs = qs.annotate(
                _inside=RawSQL(
                    "cidr::inet <<= %s::inet", (str(net),),
                    output_field=BooleanField(),
                )
            ).filter(_inside=True)
        # `within=<prefix id>`: that prefix and every prefix inside it, in its
        # VRF - the prefix tree's selection. The prefix must be one the
        # reader may view; any other id answers an empty list. List-level
        # only: the space map's own ``within`` is its zoom window, and a detail
        # lookup must not be narrowed by it.
        within = None if getattr(self, "detail", None) else self.request.query_params.get("within")
        if within:
            holder = _within_prefix(self.request, within)
            if holder is None:
                return qs.none()
            from django.db.models import BooleanField
            from django.db.models.expressions import RawSQL

            qs = qs.filter(
                Q(vrf__isnull=True) if holder.vrf_id is None else Q(vrf_id=holder.vrf_id)
            ).annotate(
                _within=RawSQL("cidr::inet <<= %s::inet", (str(holder.network),),
                               output_field=BooleanField())
            ).filter(_within=True)
        qs = _apply_custom_field_scope(self.request, qs, "prefix")
        # Numeric address order, not the lexicographic CharField sort (which
        # puts 10.0.0.10 before 10.0.0.2). Postgres `inet` sorts by address
        # then mask → parent before child, v4 before v6. `::inet` (not
        # `::cidr`) tolerates a stored host-bits value like "10.0.0.5/24".
        from django.db.models.expressions import RawSQL

        return qs.annotate(_net=RawSQL("cidr::inet", ())).order_by("_net")

    # ── Space map (existing) ────────────────────────────────────────────
    @action(detail=True, methods=["get"], url_path="space-map")
    def space_map(self, request, pk=None):
        """The prefix's space map, its subnet details and next free IPs.

        ``within`` re-roots the map at a block inside the prefix (a zoom).
        ``rows=0`` skips the map (the Overview only wants the details) and
        ``details=0`` skips the details (the map tab only wants the rows).
        """
        import ipaddress

        def _int_param(name):
            try:
                return int(request.query_params[name])
            except (KeyError, ValueError, TypeError):
                return None

        max_v4 = _int_param("v4_max")
        max_v6 = _int_param("v6_max")
        # Rows past the +8 window, as runs ("Show the next row").
        deeper = min(max(_int_param("deeper") or 0, 0), 32)
        want_rows = request.query_params.get("rows") != "0"
        want_details = request.query_params.get("details") != "0"

        prefix = self.get_object()
        net = prefix.network

        # Optionally re-root the map at a sub-network of this prefix (the
        # frontend zoom). It must be a real network inside the prefix, of the
        # same family (subnet_of raises across families).
        map_net = net
        within = request.query_params.get("within")
        if within and want_rows:
            try:
                wn = ipaddress.ip_network(within, strict=False)
            except (ValueError, TypeError):
                wn = None
            if (
                wn is None or net is None or wn.version != net.version
                or not (wn == net or wn.subnet_of(net))
            ):
                return Response(
                    {"detail": "within must be a network inside this prefix."},
                    status=400,
                )
            map_net = wn

        def _details():
            if not want_details:
                return {"subnet_details": None, "next_available": []}
            return {
                "subnet_details": _subnet_details(prefix),
                "next_available": _next_available_ips(prefix, count=8),
            }

        deepest = 31 if (map_net and map_net.version == 4) else 128
        if map_net is None or map_net.prefixlen >= deepest or not want_rows:
            return Response({
                "supported": map_net is not None and map_net.prefixlen < deepest,
                "root": str(map_net) if map_net else None,
                "context": None,
                **_details(),
                "rows": [],
            })

        # child_nets are ipaddress network instances; cidr_to_pk lets the
        # frontend deep-link a "used" cell to /prefixes/{id}/ without a second
        # round trip. ``context`` is the most specific prefix holding a zoomed
        # view - the prefix its free blocks belong to.
        from auth_api import rbac

        from . import prefix_space as fs
        from .address_plan import is_reserved

        child_nets = []
        hidden_nets = set()
        cidr_to_pk: dict[str, str] = {}
        # The role and description of the visible prefixes that carry a role.
        labelled: dict[str, dict] = {}
        label_nets: dict = {}
        reserved_nets = set()
        container_nets = set()
        plain_names: dict[str, str] = {}
        plain: list[dict] = []
        roles: dict[str, dict] = {}
        context = None
        zoomed = map_net != net
        # Every prefix inside this one takes space, as in the list's free
        # rows (prefix_space.prefixes_inside), so a block drawn free is
        # really free. Only the ones the caller may view are named, linked
        # or used as the zoom's context: a site-scoped user must not learn
        # another site's child prefixes.
        inside = fs.prefixes_inside(prefix.tenant_id, {prefix.vrf_id}, [str(net)])
        visible = set(
            rbac.restrict_queryset(inside, request.user, prefix.tenant, "prefix", "view")
            .values_list("pk", flat=True)
        )
        for sib in inside.select_related("role", "status").only(
            "id", "cidr", "description", "role__id", "role__name", "role__color",
            "status__slug",
        ):
            sn = sib.network
            if sn is None:
                continue
            seen = sib.pk in visible
            try:
                if not seen and map_net.subnet_of(sn):
                    # A hidden prefix holding (or being) the zoomed block
                    # takes all of it: drawn as its two halves, both taken,
                    # unnamed.
                    for half in map_net.subnets(prefixlen_diff=1):
                        child_nets.append(half)
                        hidden_nets.add(half)
                elif sn.subnet_of(map_net):
                    child_nets.append(sn)
                    if is_reserved(sib.status):
                        reserved_nets.add(sn)
                    if fs.is_container(sib):
                        container_nets.add(sn)
                    if seen:
                        cidr_to_pk[str(sn)] = str(sib.id)
                        if not sib.role_id:
                            if sib.description:
                                plain_names[str(sn)] = sib.description
                            if sn != map_net:
                                plain.append({
                                    "id": str(sib.id), "cidr": str(sn),
                                    "description": sib.description[:120],
                                })
                        if sib.role_id:
                            role_id = str(sib.role_id)
                            label_nets[sn] = (str(sib.id), role_id)
                            roles[role_id] = _role_mini(sib.role)
                            labelled[str(sib.id)] = {
                                "cidr": str(sn), "role": role_id,
                                "description": sib.description,
                            }
                    else:
                        hidden_nets.add(sn)
                if seen and zoomed and map_net.subnet_of(sn) and (
                    context is None or sn.prefixlen > context[0]
                ):
                    context = (sn.prefixlen, str(sib.id), str(sn),
                               _role_mini(sib.role) if sib.role_id else None, sib.status)
            except (TypeError, ValueError):
                continue
        # The depth preference trims the overview. Once a zoom has gone past
        # it, it has nothing left to trim, so the zoomed view draws its full
        # window instead of a single row per click.
        if zoomed:
            cap = max_v4 if map_net.version == 4 else max_v6
            if cap is not None and map_net.prefixlen >= cap:
                max_v4 = max_v6 = None

        hidden_nets -= {n for n in child_nets if str(n) in cidr_to_pk}
        # The view's free space is in a Reserved prefix: held for later.
        held = is_reserved(context[4] if context else prefix.status)
        facts: dict[str, dict] = {}
        rows = _build_space_map(
            map_net, child_nets=child_nets, tenant=prefix.tenant,
            vrf=prefix.vrf, max_v4=max_v4, max_v6=max_v6, deeper=deeper,
            hidden=hidden_nets, labels=label_nets, label_facts=facts,
            reserved=reserved_nets, held=held, containers=container_nets,
        )
        # Stamp prefix_id onto every "used" cell so the React map can link
        # the right cell to the right detail page.
        for row in rows:
            for cell in row["cells"]:
                if cell["used"] and cell["overlap_with"]:
                    cell["prefix_id"] = cidr_to_pk.get(cell["overlap_with"][0])
                    # A prefix without a role goes by its description.
                    if cell["exact"] and cell["cidr"] in plain_names:
                        cell["name"] = plain_names[cell["cidr"]][:120]
        return Response({
            "supported": True,
            "root": str(map_net),
            "context": (
                {"id": context[1], "cidr": context[2], "role": context[3]}
                if context else None
            ),
            "reserved": held,
            # The roles the map refers to by id, and the largest labelled
            # prefixes: what each is for and what is in it.
            "roles": roles,
            "labels": {k: {**labelled[k], **v} for k, v in facts.items()},
            "labels_more": len(labelled) - len(facts),
            # The prefixes without a role, named beside the labels: all of them
            # while they are few, else only those in no other prefix here.
            "plain": _space_map_plain(plain, label_nets, len(facts)),
            **_details(),
            "rows": rows,
            # The row a deeper=+1 request would add, or None.
            "more": (
                _space_map_next_row(
                    map_net, rows[-1]["prefixlen"], max_v4=max_v4, max_v6=max_v6
                )
                if rows else None
            ),
        })

    # ── Nested IPs ──────────────────────────────────────────────────────
    @action(detail=True, methods=["get"], url_path="ips")
    def ips(self, request, pk=None):
        """List every IP address registered inside this prefix.

        Sorted by numeric address so contiguous ranges show together. No
        pagination yet - typical prefixes have hundreds of IPs at most;
        we'll add it when a customer pushes that envelope.
        """
        import ipaddress as ip

        from auth_api import rbac

        prefix = self.get_object()
        # Row/site scope the child IPs - the prefix being viewable doesn't imply
        # ipaddress.view on every IP inside it (a site-scoped or absent
        # ipaddress grant must not enumerate them). Mirrors DeviceViewSet.ips /
        # InterfaceViewSet.ips.
        qs = rbac.restrict_queryset(
            # annotate_dhcp feeds the serializer's `dhcp` flag - this pane builds
            # its own queryset, so it needs the same counts IPAddressViewSet adds.
            annotate_dhcp(
                IPAddress.objects
                .filter(prefix=prefix)
                .select_related(
                    "status", "role", "assigned_device", "assigned_vm",
                    "prefix__vlan__zone",
                )
                .prefetch_related(TAGS)
            ),
            request.user, prefix.tenant, "ipaddress", "view",
        )
        # IPAddressField is a string; sort numerically so 10.0.0.2 lands
        # before 10.0.0.10 - Django's default lexicographic sort doesn't.
        rows = sorted(qs, key=lambda r: int(ip.ip_address(r.ip_address)))
        # Pass the request in context so the serializer's per-object `permissions`
        # (change/delete) resolves for the current user - without it every row
        # reports change:false and the table's Edit/Delete row actions vanish.
        ser = IPAddressSerializer(rows, many=True, context=self.get_serializer_context())
        # The scope pool ranges on this prefix, so the pane can shade *free*
        # addresses (which have no IPAddress row) as DHCP-scope space too.
        # Exclusions ride along - they carve holes in the pool that must not be
        # shaded. Reverse accessor - no integrations import.
        dhcp_ranges = [
            {
                "scope_id": s.scope_id, "name": s.name,
                "start": s.start_range, "end": s.end_range,
                "exclusions": [
                    {"start": e.start_address, "end": e.end_address}
                    for e in s.exclusions.all()
                ],
            }
            for s in prefix.dhcp_scopes.prefetch_related("exclusions")
            if s.start_range and s.end_range
        ]
        return Response(
            {"count": len(rows), "results": ser.data, "dhcp_ranges": dhcp_ranges}
        )

    # ── Populate a pool of addresses ─────────────────────────────────────
    @action(detail=True, methods=["post"], url_path="populate")
    def populate(self, request, pk=None):
        """Bulk-create host IP rows across a range - "add a pool of addresses".

        Body: ``{start, end, status_id?, role_id?, description?}``. Every address
        in ``[start, end]`` that doesn't already exist is created as an IP in this
        prefix; addresses that already exist (per tenant + VRF) and the prefix's
        own network/broadcast are skipped. Capped at ``POOL_MAX`` per call so one
        request can't mint an unbounded number of rows.
        """
        import ipaddress as ipmod

        from auth_api import rbac

        POOL_MAX = 1024
        prefix = self.get_object()  # enforces prefix `view` + tenant scope
        tenant = prefix.tenant
        user = request.user

        # `ipaddress.add` is its own grant - a viewable prefix doesn't confer it.
        if not rbac.has_action(user, tenant, "ipaddress", "add"):
            raise PermissionDenied("You do not have permission to add IP addresses.")
        allowed_sites = rbac.site_scope(user, tenant, "ipaddress", "add")
        if allowed_sites is not None and prefix.site_id not in allowed_sites:
            raise PermissionDenied(
                "Adding addresses in this prefix's site is outside your scope."
            )

        net = ipmod.ip_network(prefix.cidr, strict=False)
        try:
            start = ipmod.ip_address(str(request.data.get("start", "")))
            end = ipmod.ip_address(str(request.data.get("end", "")))
        except ValueError as exc:
            raise ValidationError(
                {"start": "Provide valid start and end addresses."}
            ) from exc
        if start.version != end.version or start.version != net.version:
            raise ValidationError({"start": "Addresses must match the prefix family."})
        if int(start) > int(end):
            raise ValidationError({"end": "End address is before the start address."})
        if start not in net or end not in net:
            raise ValidationError({"start": f"The range must lie inside {prefix.cidr}."})
        total = int(end) - int(start) + 1
        if total > POOL_MAX:
            raise ValidationError(
                {"end": f"That range is {total} addresses; the limit is {POOL_MAX} "
                        "per pool - add it in smaller ranges."}
            )

        # FK options must resolve inside this tenant (bypasses the serializer).
        status_id = request.data.get("status_id") or None
        role_id = request.data.get("role_id") or None
        if status_id and not Status.objects.filter(pk=status_id, tenant=tenant).exists():
            raise ValidationError({"status_id": "Not found in this tenant."})
        if role_id and not IPRole.objects.filter(pk=role_id, tenant=tenant).exists():
            raise ValidationError({"role_id": "Not found in this tenant."})
        description = text_of(request.data, "description")

        wanted = [str(ipmod.ip_address(n)) for n in range(int(start), int(end) + 1)]
        if prefix.allocate_from_ranges:
            # Only the prefix's ranges are allocatable - a pool outside them
            # is refused outright, one straddling them is cut to the ranges.
            spans = prefix.allocation_spans()
            inside = [
                a for a in wanted
                if any(lo <= int(ipmod.ip_address(a)) <= hi for lo, hi in spans)
            ]
            if not inside:
                raise ValidationError({
                    "start": f"{prefix.cidr} allocates only from its ranges - "
                             "pick a span inside one of them."
                })
            wanted = inside
        # Never mint an address that is not a host as a row: the v4 network
        # and broadcast, the v6 Subnet-Router anycast (the shared host rule).
        from .models import non_host_addresses

        skip_addrs = {str(a) for a in non_host_addresses(net)}
        # An address is unique per VRF, not per prefix - dedupe against that.
        existing = set(
            IPAddress.objects.filter(
                tenant=tenant, vrf=prefix.vrf, ip_address__in=wanted
            ).values_list("ip_address", flat=True)
        )
        to_create = [a for a in wanted if a not in existing and a not in skip_addrs]

        created = []
        with transaction.atomic():
            for addr in to_create:
                obj = IPAddress(
                    tenant=tenant, vrf=prefix.vrf, prefix=prefix, site=prefix.site,
                    ip_address=addr, status_id=status_id, role_id=role_id,
                    description=description,
                )
                obj.save()  # per-object save → audit CREATE signal fires
                created.append(obj)
            if created:
                self._assert_bulk_write_in_site_scope(
                    [o.pk for o in created], action="add"
                )
        return Response(
            {"created": len(created), "skipped": len(wanted) - len(to_create)},
            status=drf_status.HTTP_201_CREATED,
        )

    # ── Bulk delete ─────────────────────────────────────────────────────
    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        """POST {ids: [...]} → 200 {deleted, moved, removed}. IDs not in the
        tenant are silently skipped. Addresses on the prefixes move up to
        the longest prefix that still contains them, exactly as a single
        delete does (#207); only addresses nothing else covers fall."""
        ids = bulk_ids(request, MAX_IDS)
        with transaction.atomic():
            _qs = self.get_queryset().filter(pk__in=ids)
            _rows = list(_qs)
            # One pass over the whole selection: an address only lands on a
            # prefix that outlives this call (#215).
            out = reparent_ips_out_of_batch(_rows)
            # The selected rows only: delete() counts every row it took
            # along (check results, history), which read as thousands.
            _, by_model = _qs.delete()
            deleted = by_model.get(_qs.model._meta.label, 0)
            log_bulk_delete(_rows)
        return Response(
            {
                "deleted": deleted,
                "moved": out.get("moved", 0),
                "removed": out.get("removed", 0),
            },
            status=drf_status.HTTP_200_OK,
        )

    # ── Bulk patch ──────────────────────────────────────────────────────
    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        """POST {ids: [...], fields: {status_id, vrf_id, site_id, vlan_id,
        description, auto_gateway}} → 200.

        Only the keys present in ``fields`` are touched. Tags are handled
        as add/remove sets rather than overwriting so a bulk edit can't
        accidentally wipe per-row tagging. ``status`` is a ``Status`` FK
        (post-0047): the field is ``status_id`` and carries a catalog row id.
        """
        ids = bulk_ids(request)
        fields = request.data.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValidationError({"fields": "Provide at least one field to update."})

        updates = _bulk_field_updates(
            fields,
            ("status_id", "vrf_id", "site_id", "vlan_id", "role_id", "description",
             "auto_gateway"),
        )
        if "auto_gateway" in updates and not isinstance(updates["auto_gateway"], bool):
            raise ValidationError({"auto_gateway": "Must be true or false."})
        # The serializer's field rules (#350). Its object-level rules are the
        # CIDR's own - duplicates and overlaps - which a bulk edit never sets;
        # a VRF move onto a taken CIDR is the database's 409.
        updates = clean_bulk_updates(self, updates).updates

        # Reject cross-tenant FK assignment - each *_id must resolve within the
        # active tenant (the bulk path bypasses the serializer's scoped fields).
        tenant = _get_active_tenant(self.request)
        for key, model in (
            ("status_id", Status), ("vrf_id", VRF),
            ("site_id", Site), ("vlan_id", VLAN), ("role_id", PrefixRole),
        ):
            val = fields.get(key)
            if val and not model.objects.filter(pk=val, tenant=tenant).exists():
                raise ValidationError({key: "Not found in this tenant."})
        _bulk_status_offered(fields.get("status_id"), Prefix)

        qs = self.get_queryset().filter(pk__in=ids)
        if "role_id" in updates or "site_id" in updates:
            _bulk_check_prefix_roles(qs, updates)

        with transaction.atomic():
            if "vrf_id" in updates:
                # A VRF move lands each prefix in the new VRF: the allocation
                # lock on what holds them there first, as a single move does.
                from .prefix_space_views import lock_holders

                lock_holders(getattr(tenant, "pk", None), updates["vrf_id"],
                             *qs.values_list("cidr", flat=True))
            _rows = list(qs)
            self._check_bulk_local(_rows, updates, fields.get("add_tag_ids"))
            updated_count = qs.update(**updates) if updates else qs.count()
            if "vrf_id" in updates:
                # The addresses and ranges denormalise the VRF and only
                # re-derive it on their own save; a bulk move re-homes them
                # like Prefix.save does, or they stay stranded in the old
                # VRF, invisible and holding its uniqueness slots (#208).
                moved_ids = [r.pk for r in _rows]
                IPAddress.objects.filter(prefix_id__in=moved_ids).update(vrf_id=updates["vrf_id"])
                IPRange.objects.filter(prefix_id__in=moved_ids).update(vrf_id=updates["vrf_id"])
            if updates:
                log_bulk_update(_rows, updates)
            apply_and_log_bulk_tags(
                qs,
                fields.get("add_tag_ids") or [],
                fields.get("remove_tag_ids") or [],
                tenant=_get_active_tenant(self.request),
                request=self.request,
            )
            self._assert_bulk_write_in_site_scope(_rows)

        return Response({"updated": updated_count}, status=drf_status.HTTP_200_OK)


class IPAddressViewSet(FieldWriteAllowList, CloneableMixin, TenantScopedViewSet):
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {
        "device_id": "device",
        "virtual_machine_id": "virtual_machine",
        "assigned_interface_id": "assigned_interface",
        "assigned_vm_id": "assigned_vm",
    }
    # Mirrors this viewset's own bulk_update action (see PrefixViewSet).
    editable_str_fields = ("description",)
    editable_fk_fields = {"status_id": Status, "role_id": IPRole}
    queryset = (
        IPAddress.objects
        # prefix__vlan__zone: PrefixMiniSerializer nests the VLAN (+ its zone
        # chip) - without the joins every IP row lazy-loads them.
        .select_related(
            "status", "role", "assigned_device", "prefix__vlan__zone",
            # assigned_vm: is_primary_for_vm reads the VM's primary_ip_id, so
            # without the join every VM-assigned row lazy-loads its VM (#122).
            "assigned_vm", "prefix__vrf", "prefix__site", "site",
            "assigned_interface__device",
        )
        .prefetch_related(TAGS)
        .all()
    )
    serializer_class = IPAddressSerializer
    rbac_action_map = {
        "bulk_delete": "delete", "set_gateway": "change", **object_report.RBAC_ACTIONS,
    }
    # The address itself + its device/interface assignment are identity; a clone
    # keeps the classification and lands unassigned at a fresh address.
    clone_fields = (
        "prefix", "status", "role", "dns_name", "description",
        "reservation_note", "flap_exclude",
    )

    def get_queryset(self):
        """Tenant/RBAC-scoped, with optional server-side narrowing so the
        IP-assign picker scales to very large address spaces (filter, don't
        ship millions of rows): ``?search=`` (address or DNS), ``?prefix=``,
        ``?vrf=``, ``?site=``, ``?assigned_interface=``, ``?assigned_vm=``, ``?unassigned=1``,
        ``?monitoring_excluded=true|false``.

        A paged list leaves the DHCP flags off and attaches them to the
        page's rows after paging, so a deep page does not evaluate them for
        every row OFFSET skips (#372)."""
        qs = super().get_queryset()
        if getattr(self, "action", None) != "list" or self.paginator is None:
            qs = annotate_dhcp(qs)
        if not self.request:
            return qs
        p = self.request.query_params
        # An address typed in any spelling (2001:0db8::1, fully expanded,
        # upper case) matches the stored compressed form (#382).
        search = normalise_ip_term(p.get("search", "").strip())
        if search:
            # Closest match first: exact, then prefix, then substring - typing
            # "10.0.0.13" must put .13 above .130-.139 (the assign picker
            # surfaced whatever join order fell out otherwise). Numeric inet
            # order inside each band.
            from django.db.models import Case, IntegerField, Value, When
            from django.db.models.expressions import RawSQL

            qs = (
                qs.filter(
                    Q(ip_address__icontains=search)
                    | Q(dns_name__icontains=search)
                )
                .annotate(
                    _match=Case(
                        When(ip_address__iexact=search, then=Value(0)),
                        When(dns_name__iexact=search, then=Value(0)),
                        When(ip_address__istartswith=search, then=Value(1)),
                        When(dns_name__istartswith=search, then=Value(1)),
                        default=Value(2),
                        output_field=IntegerField(),
                    ),
                    _addr=RawSQL("ip_address::inet", ()),
                )
                .order_by("_match", "_addr")
            )
        if dns_name := p.get("dns_name"):
            # Exact, unlike `search` above: the DNS name page asks "which
            # addresses carry this name", and icontains would over-answer.
            qs = qs.filter(dns_name__iexact=dns_name.strip().rstrip("."))
        if prefix := p.get("prefix"):
            qs = qs.filter(prefix_id=prefix)
        if vrf := p.get("vrf"):
            if vrf == "global":
                qs = qs.filter(prefix__vrf__isnull=True)
            else:
                qs = qs.filter(prefix__vrf_id=vrf)
        if not getattr(self, "detail", None) and (within := p.get("within")):
            # The prefix tree's selection: addresses on that prefix or on any
            # prefix inside it (hidden ones too - the addresses are still
            # filtered by their own visibility above). List-level only.
            holder = _within_prefix(self.request, within)
            if holder is None:
                return qs.none()
            from django.db.models import BooleanField
            from django.db.models.expressions import RawSQL

            inside = Prefix.objects.filter(
                tenant_id=holder.tenant_id,
            ).filter(
                Q(vrf__isnull=True) if holder.vrf_id is None else Q(vrf_id=holder.vrf_id)
            ).annotate(
                _within=RawSQL("cidr::inet <<= %s::inet", (str(holder.network),),
                               output_field=BooleanField())
            ).filter(_within=True).values("pk")
            qs = qs.filter(prefix_id__in=inside)
        if site := p.get("site"):
            # With include_shared the site-less shared space rides along -
            # the transit networks an IP picker must still offer (#152).
            if p.get("include_shared"):
                qs = qs.filter(Q(prefix__site_id=site) | Q(prefix__site__isnull=True))
            else:
                qs = qs.filter(prefix__site_id=site)
        if iface := p.get("assigned_interface"):
            qs = qs.filter(assigned_interface_id=iface)
        if vm := p.get("assigned_vm"):
            qs = qs.filter(assigned_vm_id=vm)
        # The assign picker's "Hide assigned": only addresses on no device,
        # interface, VM or VM interface.
        if p.get("unassigned") in ("1", "true"):
            qs = qs.filter(
                assigned_device__isnull=True, assigned_interface__isnull=True,
                assigned_vm__isnull=True, assigned_vm_interface__isnull=True,
            )
        # Everything a device / VM uses - assigned to it, to one of its
        # interfaces, or in its primary/OOB/secondary slot (api/ip_usage.py).
        for param, kind, model in (
            ("device", "device", Device), ("virtual_machine", "vm", VirtualMachine),
        ):
            if ref := p.get(param):
                try:
                    owner = model.objects.filter(
                        pk=ref, tenant=_get_active_tenant(self.request)
                    ).first()
                except (ValueError, DjangoValidationError):
                    owner = None
                if owner is None:
                    return qs.none()
                qs = qs.filter(ip_usage.addresses_q(kind, owner))
        if role := p.get("role"):
            qs = qs.filter(role_id=role)
        if status := p.get("status"):
            qs = qs.filter(status_id=status)
        excluded = (p.get("monitoring_excluded") or "").lower()
        if excluded in ("true", "1", "false", "0"):
            qs = qs.filter(monitoring_excluded=excluded in ("true", "1"))
        if scope := p.get("scope"):
            # Scope is derived from the address, not a DB column, so it can't be
            # a plain ``.filter()``. Classify only the already-narrowed set and
            # restrict to the matching pks. Reuse the dashboard classifier so the
            # facet, this filter, and the dashboard counts agree.
            from api.dashboard_views import _classify_ip_scope

            ids = [
                pk
                for pk, addr in qs.values_list("pk", "ip_address")
                if (_classify_ip_scope(addr) or "").lower() == scope
            ]
            qs = qs.filter(pk__in=ids)
        qs = _tag_params_filter(qs, p)
        return _apply_custom_field_scope(self.request, qs, "ipaddress")

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        if page is not None and getattr(self, "action", None) == "list":
            attach_dhcp_flags(page)
        return page

    @object_report.describe_schema(object_report.IP)
    @object_report.report_schema(object_report.IP)
    @action(detail=False, methods=["get", "post"], url_path="report")
    def report(self, request):
        """A PDF report of these objects (api.object_report); GET says what
        one can hold."""
        return object_report.export(request, object_report.IP)

    @object_report.file_schema(object_report.IP)
    @action(detail=False, methods=["get"], url_name="report-file",
            url_path=r"report/file/(?P<token>[A-Za-z0-9_-]+)")
    def report_file(self, request, token=None):
        return object_report.export_file(request, object_report.IP, token)

    @object_report.job_schema(object_report.IP)
    @action(detail=False, methods=["get"], url_name="report-job",
            url_path=r"report/job/(?P<token>[A-Za-z0-9_-]+)")
    def report_job(self, request, token=None):
        return object_report.job_status(request, object_report.IP, token)

    @object_report.job_file_schema(object_report.IP)
    @action(detail=False, methods=["get"], url_name="report-job-file",
            url_path=r"report/job/(?P<token>[A-Za-z0-9_-]+)/file")
    def report_job_file(self, request, token=None):
        return object_report.job_file(request, object_report.IP, token)

    @action(detail=True, methods=["post"], url_path="set-gateway")
    def set_gateway(self, request, pk=None):
        """Make this address the gateway of its prefix. Needs the right to
        change both. An address without a role gets the gateway role, and the
        one that had it loses it."""
        from auth_api import rbac

        from .gateway import changeable_addresses, set_gateway

        ip = self.get_object()
        tenant = _get_active_tenant(request)
        if ip.prefix_id is None:
            raise ValidationError({"detail": "This address is in no prefix."})
        if not rbac.can_act_on(request.user, tenant, "prefix", "change", ip.prefix):
            raise PermissionDenied("You may not change this address's prefix.")
        with transaction.atomic():
            set_gateway(ip, changeable_addresses(request.user, tenant))
            response = Response(self.get_serializer(ip).data)
            self._assert_write_in_site_scope(response, "change")
        return response

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = bulk_ids(request)
        with transaction.atomic():
            _qs = self.get_queryset().filter(pk__in=ids)
            _rows = list(_qs)
            # The selected rows only: delete() counts every row it took
            # along (check results, history), which read as thousands.
            _, by_model = _qs.delete()
            deleted = by_model.get(_qs.model._meta.label, 0)
            log_bulk_delete(_rows)
        return Response({"deleted": deleted}, status=drf_status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        """POST {ids, fields:{status_id, role_id, add_tag_ids, remove_tag_ids}}."""
        ids = bulk_ids(request)
        fields = request.data.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValidationError({"fields": "Provide at least one field to update."})

        updates = _bulk_field_updates(fields, ("status_id", "role_id", "description"))
        # The serializer's field rules (#350). Its object-level rules concern
        # the address and its prefix, which a bulk edit never sets.
        updates = clean_bulk_updates(self, updates).updates

        # Reject cross-tenant FK assignment - the bulk path bypasses the
        # serializer's tenant-scoped fields (issue #59).
        tenant = _get_active_tenant(self.request)
        for key, model in (("status_id", Status), ("role_id", IPRole)):
            val = fields.get(key)
            if val and not model.objects.filter(pk=val, tenant=tenant).exists():
                raise ValidationError({key: "Not found in this tenant."})
        _bulk_status_offered(fields.get("status_id"), IPAddress)

        qs = self.get_queryset().filter(pk__in=ids)

        with transaction.atomic():
            _rows = list(qs)
            self._check_bulk_local(_rows, updates, fields.get("add_tag_ids"))
            updated_count = qs.update(**updates) if updates else qs.count()
            if updates:
                log_bulk_update(_rows, updates)
            apply_and_log_bulk_tags(
                qs,
                fields.get("add_tag_ids") or [],
                fields.get("remove_tag_ids") or [],
                tenant=_get_active_tenant(self.request),
                request=self.request,
            )
            self._assert_bulk_write_in_site_scope(_rows)

        return Response({"updated": updated_count}, status=drf_status.HTTP_200_OK)


# ─── Pickers ────────────────────────────────────────────────────────────
#
# Light list endpoints used by the React form pickers. No pagination -
# pickers always show every option in the active tenant so the user can
# scroll/search inside the combobox.

class _PickerPagination(StablePagination):
    page_size = 500
    max_page_size = 5000


class VRFViewSet(CatalogLocalityMixin, CloneableMixin, TenantScopedViewSet):
    queryset = (
        VRF.objects
        .prefetch_related("import_targets", "export_targets", TAGS)
        .all()
        .order_by(NATURAL_NAME)
    )
    serializer_class = VRFSerializer
    pagination_class = StandardPagination
    rbac_action_map = {"bulk_delete": "delete"}
    # Name + RD are the unique identity; carry the policy/target wiring.
    clone_fields = (
        "color", "description", "enforce_unique",
        "import_targets", "export_targets",
    )

    def get_serializer_class(self):
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return VRFPickerSerializer
        return VRFSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        # Per-row figures come with the page: one correlated count per
        # related table, not three COUNT queries per VRF (#196). A VRF spans
        # sites, so each counts the rows the reader may view (#448).
        qs = qs.annotate(
            prefix_n=_visible_n(self, "prefixes"),
            vlan_n=_visible_n(self, "vlans"),
            ip_n=_visible_n(self, "ip_addresses"),
        )
        if not self.request:
            return qs
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = (
                qs.filter(name__icontains=search)
                | qs.filter(rd__icontains=search)
                | qs.filter(description__icontains=search)
            ) | qs.filter(cf_text_q(qs.model, search))
        rt = self.request.query_params.get("rt")
        if rt:
            qs = qs.filter(import_targets__id=rt) | qs.filter(export_targets__id=rt)
            qs = qs.distinct()
        return qs

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = bulk_ids(request)
        with transaction.atomic():
            _qs = self.get_queryset().filter(pk__in=ids)
            _rows = list(_qs)
            # The selected rows only: delete() counts every row it took
            # along (check results, history), which read as thousands.
            _, by_model = _qs.delete()
            deleted = by_model.get(_qs.model._meta.label, 0)
            log_bulk_delete(_rows)
        return Response({"deleted": deleted}, status=drf_status.HTTP_200_OK)


class RouteTargetViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    queryset = (
        RouteTarget.objects
        .prefetch_related("importing_vrfs", "exporting_vrfs", TAGS)
        .all()
        .order_by(NATURAL_NAME)
    )
    serializer_class = RouteTargetSerializer
    pagination_class = StandardPagination
    rbac_action_map = {"bulk_delete": "delete"}

    def get_serializer_class(self):
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return RouteTargetPickerSerializer
        return RouteTargetSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request:
            return qs
        # The VRF counts are over the VRFs the reader may view (#448), so
        # only those are prefetched.
        f = view_filter(self.request, VRF)
        vrfs = VRF.objects.none() if f is None else VRF.objects.filter(f)
        qs = qs.prefetch_related(None).prefetch_related(
            Prefetch("importing_vrfs", queryset=vrfs),
            Prefetch("exporting_vrfs", queryset=vrfs),
            TAGS,
        )
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(name__icontains=search) | qs.filter(description__icontains=search) | qs.filter(cf_text_q(qs.model, search))
        return qs

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = bulk_ids(request)
        with transaction.atomic():
            _qs = self.get_queryset().filter(pk__in=ids)
            _rows = list(_qs)
            # The selected rows only: delete() counts every row it took
            # along (check results, history), which read as thousands.
            _, by_model = _qs.delete()
            deleted = by_model.get(_qs.model._meta.label, 0)
            log_bulk_delete(_rows)
        return Response({"deleted": deleted}, status=drf_status.HTTP_200_OK)


class SiteViewSet(SiteEquipmentMixin, ImageAttachmentMixin, TenantScopedViewSet):
    queryset = Site.objects.prefetch_related(TAGS, "vrfs").all().order_by(NATURAL_NAME)
    serializer_class = SiteSerializer
    pagination_class = StandardPagination
    rbac_action_map = {"bulk_delete": "delete", **SiteEquipmentMixin.equipment_rbac}

    def get_serializer_class(self):
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return SitePickerSerializer
        return SiteSerializer

    def get_queryset(self):
        # The four counts the list shows, one subquery each per page instead
        # of a count per row (#180); the rest are detail-only.
        def _n(model):
            return Coalesce(
                Subquery(
                    model.objects.filter(site_id=OuterRef("pk")).order_by()
                    .values("site_id").annotate(c=Count("*")).values("c")[:1]
                ),
                0,
            )

        if self.action == "capacity_overview":
            # The capacity reads the site's id and name; it loads the rest.
            return super().get_queryset().prefetch_related(None)
        qs = super().get_queryset().annotate(
            prefix_n=_n(Prefix), vlan_n=_n(VLAN), device_n=_n(Device),
            vm_n=_n(VirtualMachine),
        )
        if not self.request:
            return qs
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = (
                qs.filter(name__icontains=search)
                | qs.filter(code__icontains=search)
                | qs.filter(location__icontains=search)
                | qs.filter(description__icontains=search)
            ) | qs.filter(cf_text_q(qs.model, search))
        # Sites within a region - powers the region detail page's Sites tab.
        region = self.request.query_params.get("region")
        if region:
            qs = qs.filter(region_id=region)
        return qs

    @extend_schema(
        summary="The site's rack capacity, floor plan by floor plan",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "`totals` for the site's racks you may view; `floor_plans`: per "
                "floor plan of the site you may view, the `totals` and `racks` of "
                "the site's racks on it and `tiles` - its rack tiles only (`rack_id`, "
                "`x`, `y`, `w`, `h`, `orientation`) with `grid_width` / "
                "`grid_height`; `unplaced`: the racks on no floor plan. A rack "
                "carries `u_height`, `u_used`, `u_pct`, `power` (with `supply`: "
                "`feed`, `pdu_rating` or null), `cooling` (heat against its "
                "cooling capacity), `ports`, `panel_ports` and `device_count`; "
                "`totals` add them up, with `racks`, `devices`, under `power` "
                "how many racks have only their PDUs' rating (`pdu_rating`) or "
                "no supply figure (`no_supply`), and under `cooling` how many "
                "have a cooling capacity (`budget`) or none (`no_supply`). "
                "`count_virtual` says whether virtual interfaces were counted."
            ),
        ),
    )
    @action(detail=True, methods=["get"], url_path="capacity")
    def capacity_overview(self, request, pk=None):
        """The site page's Capacity tab (#247), in a fixed number of queries
        (api.site_capacity)."""
        from .site_capacity import site_capacity

        return Response(site_capacity(request, self.get_object()))

    @extend_schema(
        summary="Every site with its risk and what it holds",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "One row per site the caller may view, worst `risk` first. A number "
                "is null where the caller may not view what it counts. `linked` "
                "names the numbers the matching filtered list shows too."
            ),
        ),
        parameters=[
            OpenApiParameter("site", OpenApiTypes.STR, OpenApiParameter.QUERY,
                             description="Only these sites: comma-separated ids."),
            OpenApiParameter("region", OpenApiTypes.STR, OpenApiParameter.QUERY,
                             description="Only the sites of these regions and their "
                                         "sub-regions: comma-separated ids."),
        ],
    )
    @action(detail=False, methods=["get"], url_path="overview")
    def overview(self, request):
        """The Sites page's Overview (docs/features/site-overview.md), in a
        fixed number of queries (api.site_overview)."""
        from .site_overview import site_overview

        return Response(site_overview(request, self._tenant_or_403()))

    @action(detail=False, methods=["get"], url_path="geocode")
    def geocode(self, request):
        """Address → coordinates via OpenStreetMap (Nominatim), so the site
        form can fill latitude/longitude from the address line. Same policy
        posture as the region boundary lookup: one request per operator
        click, identifying User-Agent, result stored on the site."""
        from .nominatim import nominatim_search

        q = (request.query_params.get("q") or "").strip()
        if not q:
            raise ValidationError({"q": "Type an address."})
        try:
            rows = nominatim_search(q, language=request.META.get("HTTP_ACCEPT_LANGUAGE", ""))
        except Exception as exc:  # noqa: BLE001 - surfaced, not raised
            reason = public_error(exc, "see the server log", expected=NETWORK_ERRORS)
            return Response(
                {"detail": f"OpenStreetMap lookup failed: {reason}"},
                status=502,
            )
        candidates = []
        for row in rows:
            try:
                lat, lon = float(row["lat"]), float(row["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            candidates.append({
                "label": row.get("display_name") or q,
                "kind": f"{row.get('category', '')}/{row.get('type', '')}",
                "latitude": lat,
                "longitude": lon,
            })
        return Response({"results": candidates})

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = bulk_ids(request)
        with transaction.atomic():
            _qs = self.get_queryset().filter(pk__in=ids)
            _rows = list(_qs)
            # The selected rows only: delete() counts every row it took
            # along (check results, history), which read as thousands.
            _, by_model = _qs.delete()
            deleted = by_model.get(_qs.model._meta.label, 0)
            log_bulk_delete(_rows)
        return Response({"deleted": deleted}, status=drf_status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        ids = bulk_ids(request)
        fields = request.data.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValidationError({"fields": "Provide at least one field to update."})

        qs = self.get_queryset().filter(pk__in=ids)
        updates = _bulk_field_updates(fields, ("gateway_policy", "location", "color", "icon"))
        updates.update(_marker_updates(fields, ("color", "icon")))
        # Choices and lengths as the edit form's PATCH checks them (#350).
        updates = clean_bulk_updates(self, updates).updates

        with transaction.atomic():
            _rows = list(qs)
            self._check_bulk_local(_rows, updates, fields.get("add_tag_ids"))
            updated_count = qs.update(**updates) if updates else qs.count()
            if updates:
                log_bulk_update(_rows, updates)
            apply_and_log_bulk_tags(
                qs,
                fields.get("add_tag_ids") or [],
                fields.get("remove_tag_ids") or [],
                tenant=_get_active_tenant(self.request),
                request=self.request,
            )
        return Response({"updated": updated_count}, status=drf_status.HTTP_200_OK)


class VLANViewSet(TableListMixin, FieldWriteAllowList, CloneableMixin, TenantScopedViewSet):
    # Mirrors this viewset's own bulk_update action (see PrefixViewSet).
    editable_str_fields = ("description",)
    editable_fk_fields = {"site_id": Site, "zone_id": Zone, "vrf_id": VRF, "status_id": Status}
    queryset = (
        VLAN.objects.select_related("site", "group", "zone", "vrf", "status")
        .prefetch_related(TAGS).all().order_by("vlan_id", "pk")
    )
    serializer_class = VLANSerializer
    pagination_class = StandardPagination
    # Server paging, sorting and facets for the list page (#549).
    table_spec = list_specs.VLAN_TABLE
    rbac_action_map = {"bulk_delete": "delete"}
    # The VID (vlan_id) + name are the identity; carry site/group/description.
    clone_fields = ("site", "group", "description")

    def get_serializer_class(self):
        # Picker callers pass ?picker=1 for the lightweight shape used in
        # form combos. List/detail use the full read+write serializer.
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return VLANPickerSerializer
        return VLANSerializer

    def get_queryset(self):
        # The prefix count as one subquery per page instead of a count per
        # row (#179). A subquery, not a join Count: the tags prefetch and a
        # joined aggregate would multiply.
        # Only the prefixes the reader may view: a shared VLAN's prefixes
        # may sit at other sites (#448).
        qs = super().get_queryset().annotate(
            prefix_n=_visible_n(self, "prefixes")
        )
        if not self.request:
            return qs
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(name__icontains=search) | qs.filter(description__icontains=search) | qs.filter(cf_text_q(qs.model, search))
            if search.isdecimal():
                qs = qs | super().get_queryset().filter(vlan_id=int(search))
        site = self.request.query_params.get("site")
        if site:
            qs = qs.filter(site_id=site)
        group = self.request.query_params.get("group")
        if group:
            qs = qs.filter(group_id=group)
        vrf = self.request.query_params.get("vrf")
        if vrf:
            qs = qs.filter(vrf_id=vrf)
        status = self.request.query_params.get("status")
        if status:
            qs = qs.filter(status_id__in=[s for s in status.split(",") if s])
        return _apply_custom_field_scope(self.request, qs, "vlan")

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = bulk_ids(request)
        with transaction.atomic():
            _qs = self.get_queryset().filter(pk__in=ids)
            _rows = list(_qs)
            # The selected rows only: delete() counts every row it took
            # along (check results, history), which read as thousands.
            _, by_model = _qs.delete()
            deleted = by_model.get(_qs.model._meta.label, 0)
            log_bulk_delete(_rows)
        return Response({"deleted": deleted}, status=drf_status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        ids = bulk_ids(request)
        fields = request.data.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValidationError({"fields": "Provide at least one field to update."})

        updates = _bulk_field_updates(
            fields, ("site_id", "group_id", "zone_id", "vrf_id", "status_id", "description"))
        # The serializer's field rules (#350). Its object-level rules - the
        # group range and the VID namespace - are check_vlan_moves below.
        updates = clean_bulk_updates(self, updates).updates

        # Reject cross-tenant FK assignment (issue #59).
        tenant = _get_active_tenant(self.request)
        val = fields.get("site_id")
        if val and not Site.objects.filter(pk=val, tenant=tenant).exists():
            raise ValidationError({"site_id": "Not found in this tenant."})
        # Local catalogs sit behind the site fence too, as on the edit form.
        for key, model in (("zone_id", Zone), ("vrf_id", VRF), ("status_id", Status)):
            resolve_fenced(request, tenant, model, fields.get(key), key)
        _bulk_status_offered(fields.get("status_id"), VLAN)

        qs = self.get_queryset().filter(pk__in=ids)
        group = None
        if "group_id" in updates:
            group = resolve_group(request, tenant, updates["group_id"])
            updates["group_id"] = group.pk if group else None

        with transaction.atomic():
            _rows = list(qs)
            self._check_bulk_local(_rows, updates, fields.get("add_tag_ids"))
            # The edit form's group range and VID namespace rules (#176).
            check_vlan_moves(_rows, updates, group, tenant)
            updated_count = qs.update(**updates) if updates else qs.count()
            if updates:
                log_bulk_update(_rows, updates)
            apply_and_log_bulk_tags(
                qs,
                fields.get("add_tag_ids") or [],
                fields.get("remove_tag_ids") or [],
                tenant=_get_active_tenant(self.request),
                request=self.request,
            )
            self._assert_bulk_write_in_site_scope(_rows)
        return Response({"updated": updated_count}, status=drf_status.HTTP_200_OK)


class TagViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    """Read+write Tags - tenant-scoped, plus legacy deployment-global rows.

    A tag belongs to the tenant that created it; rows with ``tenant=NULL``
    predate tag scoping and stay visible to every tenant but writable only by
    superusers (who can adopt or delete them). RBAC (`tag` add/change/delete)
    and, under enhanced site separation, owning-site locality both come from
    the tenant-scoped base + catalog mixin.

    ``?picker=1`` returns the light picker shape (no usage count); the default
    list/detail shape carries a ``usage_count`` of the tagged objects the
    reader may view, annotated in one subquery (#438).
    """

    permission_classes = [permissions.IsAuthenticated]
    pagination_class = _PickerPagination
    queryset = Tag.objects.all().order_by(NATURAL_NAME)
    serializer_class = TagManageSerializer
    # Merging deletes this tag: the row must be deletable by the caller.
    rbac_action_map = {"merge": "delete"}

    def get_serializer_class(self):
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return TagPickerSerializer
        return TagManageSerializer

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return Tag.objects.none()
        qs = (
            Tag.objects.filter(Q(tenant=tenant) | Q(tenant__isnull=True))
            .order_by(NATURAL_NAME)
        )
        if self.request:
            search = self.request.query_params.get("search", "").strip()
            if search:
                qs = qs.filter(name__icontains=search) | qs.filter(cf_text_q(qs.model, search))
        qs = restrict_for_view(self, qs)
        # The usage panel lists the objects instead; it needs no count.
        if (
            self.action not in ("usage", "duplicates", "merge")
            and self.get_serializer_class() is TagManageSerializer
        ):
            qs = qs.annotate(usage_count_annotated=tagged_count_expr(self.request))
        return qs

    def _guard_legacy(self, obj):
        if obj.tenant_id is None and not self.request.user.is_superuser:
            raise PermissionDenied(
                "This is a legacy global tag (it predates tag scoping) - "
                "only a superuser can edit or delete it."
            )

    def perform_update(self, serializer):
        self._guard_legacy(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._guard_legacy(instance)
        instance.delete()

    @action(detail=True, methods=["get"], url_path="uses")
    def uses(self, request, pk=None):
        """What the tag decides besides being shown, as numbers: ``{results: [{key,
        label, count, door}]}``. ``door``: it gives access, so no rule may set it."""
        from compliance.tag_uses import uses_of

        return Response({"results": uses_of(self.get_object())})

    @action(detail=False, methods=["get"], url_path="duplicates")
    def duplicates(self, request):
        """Names used more than once among the tags this tenant sees (trimmed,
        case ignored) - pairs left from before names were unique, to merge.
        Returns ``{count, results:[{name, ids}]}``."""
        from core.tags import duplicate_name_groups

        qs = self.get_queryset().only("id", "name")
        groups = duplicate_name_groups(qs)
        return Response({
            "count": len(groups),
            "results": [
                {"name": g[0].name, "ids": [t.pk for t in g]} for g in groups
            ],
        })

    @action(detail=True, methods=["post"], url_path="merge")
    def merge(self, request, pk=None):
        """``{into: <id>}``: move this tag's objects onto ``into`` and delete
        this tag. Needs delete on this tag and change on tags; ``into`` must be
        visible here and of the same scope or wider - the same tenant (this
        tag's site or tenant-wide) or deployment-global. A global tag merges
        only into another global tag (superuser)."""
        from auth_api import rbac
        from core.tags import merge_tags

        source = self.get_object()  # row-restricted for "delete" (rbac_action_map)
        self._guard_legacy(source)
        tenant = _get_active_tenant(request)
        user = request.user
        if not user.is_superuser and not rbac.has_action(user, tenant, "tag", "change"):
            raise PermissionDenied("Merging tags needs the change permission on tags.")
        into = (request.data or {}).get("into")
        try:
            into = int(into)
        except (TypeError, ValueError):
            raise ValidationError({"into": "A tag id."}) from None
        visible = rbac.restrict_queryset(
            Tag.objects.filter(Q(tenant=tenant) | Q(tenant__isnull=True)),
            user, tenant, "tag", "view",
        )
        target = visible.select_related("owning_site").filter(pk=into).first()
        if target is None:
            raise ValidationError({"into": "Not found in this tenant."})
        if target.pk == source.pk:
            raise ValidationError({"into": "A tag can't be merged into itself."})
        if target.tenant_id is not None and target.tenant_id != source.tenant_id:
            raise ValidationError({
                "into": "A global tag merges only into another global tag."
                if source.tenant_id is None
                else "Tags merge only within one tenant.",
            })
        if target.owning_site_id and target.owning_site_id != source.owning_site_id:
            raise ValidationError({
                "into": f"{target.name} is local to site {target.owning_site.name}; "
                "merge into a tag of the same site or a tenant-wide one.",
            })
        result = merge_tags(source, target)
        target = (
            Tag.objects.filter(pk=target.pk)
            .annotate(usage_count_annotated=tagged_count_expr(request))
            .select_related("owning_site")
            .first()
        )
        return Response({
            **result,
            "into": TagManageSerializer(target, context={"request": request}).data,
        })

    @action(detail=True, methods=["get"], url_path="usage")
    def usage(self, request, pk=None):
        """The objects carrying this tag, in the active tenant.

        Tags are global, but the objects they're attached to are tenant-
        scoped - so the breakdown is limited to the current tenant. Returns
        ``{count, results:[{type, type_label, id, name, url}]}`` where ``url``
        is the frontend detail path.
        """
        tag = self.get_object()
        tenant = _get_active_tenant(request)
        if tenant is None:
            return Response({"count": 0, "results": []})
        # (slug, label, model, name fn, frontend base path)
        specs = [
            ("prefix",      "Prefix",       Prefix,      lambda o: o.cidr,                    "/prefixes/"),
            ("ipaddress",   "IP address",   IPAddress,   lambda o: o.ip_address,              "/ips/"),
            ("vlan",        "VLAN",         VLAN,         lambda o: f"{o.vlan_id} · {o.name}", "/vlans/"),
            ("vrf",         "VRF",          VRF,          lambda o: o.name,                    "/vrfs/"),
            ("site",        "Site",         Site,         lambda o: o.name,                    "/sites/"),
            ("routetarget", "Route target", RouteTarget,  lambda o: o.name,                    "/route-targets/"),
            ("device",      "Device",       Device,       lambda o: o.name,                    "/devices/"),
        ]
        from auth_api import rbac

        results = []
        for slug, label, model, name_fn, base in specs:
            # Row/site scope each type - a site-scoped user must only see the
            # tagged objects they may actually view, not every tagged row.
            tagged = rbac.restrict_queryset(
                model.objects.filter(tags=tag, tenant=tenant).distinct(),
                request.user, tenant, slug, "view",
            )
            for o in tagged:
                results.append({
                    "type": slug,
                    "type_label": label,
                    "id": str(o.id),
                    "name": name_fn(o),
                    "url": f"{base}{o.id}",
                })
        return Response({"count": len(results), "results": results})


class CustomFieldViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    """Tenant-scoped CRUD for custom-field definitions."""

    queryset = CustomField.objects.all().order_by("weight", "label")
    serializer_class = CustomFieldSerializer

    def get_queryset(self):
        # select_related the group so the serializer's group_name/weight/collapsed
        # reads don't fire one query per field on the list/picker path.
        qs = super().get_queryset().select_related("group")
        if not self.request:
            return qs
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(label__icontains=search) | qs.filter(key__icontains=search) | qs.filter(cf_text_q(qs.model, search))
        model = self.request.query_params.get("model")
        if model:
            qs = qs.filter(applies_to__contains=[model])
        # "Which fields are in this section" - the custom-field-group detail
        # page's Fields tab. Applied after the tenant-scoped queryset above.
        group = self.request.query_params.get("group")
        if group:
            qs = qs.filter(group_id=group)
        return qs

    def _assert_key_unique(self, key, exclude_pk=None):
        tenant = self._tenant_or_403()
        qs = CustomField.objects.filter(tenant=tenant, key=key)
        if exclude_pk is not None:
            qs = qs.exclude(pk=exclude_pk)
        if qs.exists():
            raise ValidationError({"key": "A custom field with this key already exists."})

    def perform_create(self, serializer):
        self._assert_key_unique(serializer.validated_data.get("key"))
        serializer.save(
            tenant=self._tenant_or_403(),
            **self._site_default_kwargs(serializer, field_name="owning_site"),
        )

    def perform_update(self, serializer):
        key = serializer.validated_data.get("key", serializer.instance.key)
        self._assert_key_unique(key, exclude_pk=serializer.instance.pk)
        serializer.save()

    @action(detail=True, methods=["get"], url_path="scope-preview")
    def scope_preview(self, request, pk=None):
        field = self.get_object()
        model_slug = request.query_params.get("model") or (
            field.related_model if field.type == "object" else (field.applies_to or [""])[0]
        )
        from customization.object_registry import reference_model
        from customization.scopes import apply_scope_to_queryset, scope_summary

        ref = reference_model(model_slug)
        if ref is None:
            return Response({"results": [], "summary": scope_summary(field.scope_rules or {})})
        tenant = self._tenant_or_403()
        qs = ref.model.objects.all()
        if ref.tenant_field:
            qs = qs.filter(**{ref.tenant_field: tenant})
        # Row/site scope the preview rows - never reveal objects the caller
        # can't view (an arbitrary ?model= must not become a scoped-data probe).
        from auth_api import rbac
        from auth_api.object_types import is_registered

        _slug = ref.model._meta.model_name
        if is_registered(_slug):
            qs = rbac.restrict_queryset(qs, request.user, tenant, _slug, "view")
        rows = list(apply_scope_to_queryset(qs, model_slug, field.scope_rules or {})[:20])
        # A generated flow's name reads masked where an end is hidden (#453).
        from core.hidden_fields import name_masker

        masker = name_masker(ref.model._meta.label_lower, request.user, tenant)
        if masker is not None:
            masker.prime(rows)
        results = []
        for obj in rows:
            label = getattr(obj, ref.label_field, None) or str(obj)
            if masker is not None and masker.masks(obj):
                label = masker.name(obj)
            results.append({"id": str(obj.pk), "label": str(label)})
        return Response({"results": results, "summary": scope_summary(field.scope_rules or {})})


class CustomFieldGroupViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    """Tenant-scoped CRUD for custom-field section headings. Deleting a group
    just un-groups its fields (FK is SET_NULL), so no destroy guard is needed."""

    queryset = CustomFieldGroup.objects.all().order_by("weight", NATURAL_NAME)
    serializer_class = CustomFieldGroupSerializer

    def get_queryset(self):
        qs = super().get_queryset().annotate(field_count_annotated=_visible_n(self, "fields"))
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by("weight", NATURAL_NAME)

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, CustomFieldGroup)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant, **self._site_default_kwargs(serializer, field_name="owning_site"))

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()


# ─── Tenants ────────────────────────────────────────────────────────────
#
# Tenants are the scoping boundary itself, so this viewset is NOT tenant-
# filtered. Any authenticated user gets the list of tenants they're allowed
# to switch into; access control is delegated to user permissions in a
# later pass. The /switch/ action flips the session's active tenant.


class TenantGroupViewSet(EditVersionMixin, viewsets.ModelViewSet):
    """Org-scoped tenant grouping tree. Visible to any authenticated member
    (groups are navigation metadata); writes ride the same surface that
    manages tenants themselves."""

    permission_classes = [permissions.IsAuthenticated]
    pagination_class = StandardPagination
    queryset = TenantGroup.objects.select_related("parent").order_by(NATURAL_NAME)
    serializer_class = TenantGroupSerializer

    def get_permissions(self):
        # Reads stay open to members; writes need the tenantgroup right,
        # as tenants themselves do (#552).
        perms = super().get_permissions()
        if self.request and self.request.method in permissions.SAFE_METHODS:
            return perms
        from auth_api.drf import RBACObjectPermission

        return [*perms, RBACObjectPermission()]

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request:
            return qs
        user = getattr(self.request, "user", None)
        tenant_n = _all_n(TenantGroup, "tenants")
        if not (user and user.is_superuser):
            from auth_api.permissions import user_tenants

            qs = qs.filter(
                org__in=user_tenants(user).values("org_id")
            )
            # The tenants the Tenants list shows the reader (#448).
            tenant_n = Coalesce(
                Subquery(
                    Tenant.objects.filter(
                        group=OuterRef("pk"), pk__in=user_tenants(user).values("pk")
                    ).order_by().values("group").annotate(c=Count("pk")).values("c")
                ),
                0,
            )
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(name__icontains=search) | qs.filter(slug__icontains=search) | qs.filter(cf_text_q(qs.model, search))
        return qs.annotate(
            tenant_n=tenant_n,
            child_n=_all_n(TenantGroup, "children"),
        )

    def perform_create(self, serializer):
        org = Organization.objects.first()
        if org is None:
            org = Organization.objects.create(
                name="Default Organization", slug="default"
            )
        serializer.save(org=org)


NO_QUEUE_TO_DELETE = ("The job queue can't be reached, and this tenant is too large to delete "
                      "without it. Nothing was deleted. Try again in a minute.")
#: A bulk delete goes on with runs after this long.
TENANTS_AT_ONCE_SECONDS = 10


class TenantViewSet(EditVersionMixin, viewsets.ModelViewSet):
    """Tenants. Reads + ``switch``/``active`` stay open to every member (the
    tenant switcher must work for users with no explicit tenant grant), but
    WRITES are RBAC-gated on the registered ``tenant`` type - without this,
    any member of a tenant could DELETE it (single or bulk) or mint new ones,
    since the base permission is only ``IsAuthenticated``.

    A tenant that exists is written with the rights the person has in *that*
    tenant, whichever one they work in (``rbac.writable_tenants``). A new one
    has none yet: ``add`` is asked where they are, and only a grant without a
    limit to tenants gives it.
    """

    permission_classes = [permissions.IsAuthenticated]
    pagination_class = StandardPagination
    queryset = Tenant.objects.select_related("group").order_by(NATURAL_NAME)
    serializer_class = TenantSerializer
    rbac_action_map = {"bulk_delete": "delete", "bulk_update": "change", "picture": "change"}
    #: What asks for the right on each tenant it writes. Anything else that
    #: writes needs it in the active tenant as well.
    asks_per_tenant = ("update", "partial_update", "destroy", "picture",
                       "bulk_update", "bulk_delete")

    def get_permissions(self):
        perms = super().get_permissions()
        if getattr(self, "action", None) in ("switch", "active", *self.asks_per_tenant):
            return perms
        if self.request and self.request.method in permissions.SAFE_METHODS:
            return perms
        from auth_api.drf import RBACObjectPermission

        return [*perms, RBACObjectPermission()]

    def get_serializer_class(self):
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return TenantPickerSerializer
        return TenantSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request:
            return qs
        # A user may only see/act on tenants they're granted - without this any
        # authed user could GET /api/tenants/<id>/ for any tenant's metadata.
        user = getattr(self.request, "user", None)
        tenants = ()
        if not (user and user.is_superuser):
            from auth_api.permissions import user_tenants_listed

            tenants = list(user_tenants_listed(user))
            qs = qs.filter(pk__in=[t.pk for t in tenants])
        if self.get_serializer_class() is TenantPickerSerializer:
            qs = qs.filter(deleting_at=None)  # not to be chosen
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(name__icontains=search) | qs.filter(slug__icontains=search) | qs.filter(cf_text_q(qs.model, search))
        if self.get_serializer_class() is TenantSerializer:
            # The roll-up counts, one subquery each for the page (#444),
            # narrowed to the rows the reader may view in each tenant (#448).
            qs = qs.annotate(**{
                name: tenant_count_expr(self.request, rel, tenants)
                for name, rel in (
                    ("site_n", "sites"), ("prefix_n", "prefixes"),
                    ("vlan_n", "vlans"), ("ip_n", "ip_addresses"),
                )
            })
        return qs

    def _refused(self, tenants) -> list:
        """Those of ``tenants`` that this request may not write."""
        from auth_api import rbac
        from auth_api.drf import _action_for

        allowed = rbac.writable_tenants(
            self.request.user, tenants, _action_for(self, self.request), self.request.auth)
        return [t for t in tenants if t.pk not in allowed]

    def _why(self, refused) -> str:
        from auth_api.drf import _action_for

        action, token = _action_for(self, self.request), self.request.auth
        names = ", ".join(t.name for t in refused[:10])
        if len(refused) > 10:
            names += f" and {len(refused) - 10} more"
        if token is not None and any(t.pk != token.tenant_id for t in refused):
            return (f"This API token is for the tenant {token.tenant.name}. "
                    f"It can't {action} {names}.")
        which = "the tenant" if len(refused) == 1 else "these tenants:"
        return f"You don't have permission to {action} {which} {names}."

    def create(self, request, *args, **kwargs):
        with transaction.atomic():
            response = super().create(request, *args, **kwargs)
            self._still_allowed(Tenant.objects.filter(pk=response.data["id"]), "add")
        return response

    def update(self, request, *args, **kwargs):
        with transaction.atomic():
            response = super().update(request, *args, **kwargs)
            self._still_allowed(Tenant.objects.filter(pk=response.data["id"]), "change")
        return response

    def _still_allowed(self, rows, action) -> None:
        """As for every other type: nobody saves a row that their permission,
        limited by a condition, doesn't cover afterwards."""
        from auth_api import rbac

        rows = list(rows)
        allowed = rbac.writable_tenants(self.request.user, rows, action)
        out = [t.name for t in rows if t.pk not in allowed]
        if out:
            raise PermissionDenied(
                f"With these values, your permission does not cover {', '.join(out)}. "
                "Nothing was saved.")

    def perform_create(self, serializer):
        # Stamp the first (and only) Organization onto every new tenant so
        # the FK isn't required from the React form. Mirrors the assumption
        # made everywhere else in the codebase. On a fresh install there is no
        # Organization yet and no setup wizard to make one, so auto-create a
        # default one here (idempotent - only when the table is empty). Run
        # ``manage.py bootstrap`` to provision it explicitly instead.
        org = Organization.objects.first()
        if org is None:
            org = Organization.objects.create(
                name="Default Organization", slug="default"
            )
        tenant = serializer.save(org=org)
        # Seed the built-in Status catalog for the new tenant. The 0047 data
        # migration only seeded tenants that existed when it ran, so a tenant
        # created at runtime would otherwise start with an empty catalog
        # (forms would offer statuses that don't exist as rows). Idempotent.
        from .status_registry import seed_builtin_statuses
        from .role_seeds import seed_builtin_roles

        seed_builtin_statuses(tenant)
        # Same story for IP roles (gateway/HA/etc.) - migrations only seeded
        # pre-existing tenants, so seed them here too (needed for the gateway
        # role + site gateway-policy autospawn).
        seed_builtin_roles(tenant)
        # The starter dependency media (#450), editable like the roles.
        from .dependency_media_seeds import seed_builtin_media

        seed_builtin_media(tenant)
        # The starter building materials for walls and ceilings (#648).
        from .building_material_seeds import seed_builtin_materials

        seed_builtin_materials(tenant)
        # Editable Connect-protocol catalog (SSH/Telnet/RDP/HTTP-S) so the
        # device Connect menu works out of the box for a new tenant.
        from monitoring.connect_protocol_seeds import seed_builtin_connect_protocols

        seed_builtin_connect_protocols(tenant)
        # The starter sensitivity labels reports are marked with, once.
        from .sensitivity import seed_sensitivity_labels

        seed_sensitivity_labels(tenant)

    @action(detail=True, methods=["post"], url_path="switch")
    def switch(self, request, pk=None):
        tenant = self.get_object()
        if not tenant.is_active:
            raise ValidationError({"detail": f"Tenant '{tenant.name}' is inactive."})
        request.session["current_tenant_id"] = str(tenant.id)
        working_site.clear(request)  # a site belongs to one tenant
        return Response({"id": str(tenant.id), "name": tenant.name})

    @action(detail=True, methods=["post", "delete"], url_path="picture",
            parser_classes=[MultiPartParser, FormParser])
    def picture(self, request, pk=None):
        """POST a ``file`` to set the tenant's picture, DELETE to remove it.
        Superusers only: everybody in the tenant sees it."""
        from core import pictures

        if not request.user.is_superuser:
            raise PermissionDenied("Only a superuser can change a tenant's picture.")
        tenant = self.get_object()
        if request.method == "POST":
            upload = request.FILES.get("file")
            if upload is None:
                raise ValidationError({"file": "Choose a picture."})
            try:
                content, ground = pictures.fitted(upload)
            except DjangoValidationError as exc:
                raise ValidationError({"file": exc.messages}) from exc
            pictures.replace(tenant, "picture", content, picture_ground=ground)
        elif tenant.picture:
            pictures.replace(tenant, "picture", None, picture_ground="")
        return Response(TenantPickerSerializer(tenant).data)

    @action(detail=False, methods=["get"], url_path="active")
    def active(self, request):
        tid = request.session.get("current_tenant_id")
        if not tid:
            return Response({"id": None})
        try:
            tenant = Tenant.objects.get(pk=tid)
        except Tenant.DoesNotExist:
            return Response({"id": None})
        return Response(TenantPickerSerializer(tenant).data)

    def get_object(self):
        tenant = super().get_object()
        if self.request.method not in permissions.SAFE_METHODS and self.action != "switch":
            refused = self._refused([tenant])
            if refused:
                raise PermissionDenied(self._why(refused))
        if tenant.deleting_at and self.action in (
                "update", "partial_update", "switch", "picture"):
            raise tenant_lock.BeingDeleted(tenant)
        return tenant

    @extend_schema(
        summary="Delete a tenant and everything in it",
        description="A large one is deleted by a background run: 202 with ``run``, whose "
                    "``url`` says how far it is. Nobody can work in the tenant meanwhile. "
                    "All of it goes or nothing does.",
        responses={
            204: OpenApiResponse(description="Deleted."),
            202: OpenApiResponse(OpenApiTypes.OBJECT, description="``run``: it is being deleted."),
        })
    def destroy(self, request, *args, **kwargs):
        # A tenant's own catalogs (Status/VRF/Site/DeviceRole/…) PROTECT it, so a
        # plain delete always 409s once the tenant has data. This is the
        # deliberate teardown - the UI's type-the-name confirm is the guard.
        from api.io_views import KEY_REUSED
        from jobs.runs import KeyReused, QueueDown
        from jobs.runs_api import run_json

        tenant = self.get_object()
        try:
            run = self._delete(request, tenant)
        except QueueDown:
            return Response({"detail": NO_QUEUE_TO_DELETE}, status=503)
        except KeyReused:
            return Response({"detail": KEY_REUSED}, status=409)
        if run is None:
            return Response(status=drf_status.HTTP_204_NO_CONTENT)
        return Response({"run": run_json(run, request)}, status=drf_status.HTTP_202_ACCEPTED)

    def _delete(self, request, tenant, now=True):
        """Delete a small tenant (None), or start the run that does it, also when
        something wrote in a small one meanwhile: the run closes it first. Asked
        again: the run that is going on."""
        from core import tenant_delete_run as big
        from core.tenant_delete import force_delete_tenant, rows_of
        from jobs.runs_api import visible

        if not tenant.deleting_at:
            if now and rows_of(tenant, big.LARGE + 1) <= big.LARGE:
                try:
                    with transaction.atomic():
                        log_bulk_delete([tenant])
                        force_delete_tenant(tenant)
                    return None
                except DatabaseError as exc:
                    if not big.disturbed(exc):
                        raise
            return big.start(request, tenant)
        run = big.run_of(tenant)
        if run is None or not visible(request).filter(pk=run.pk).exists():
            raise tenant_lock.BeingDeleted(tenant)
        return run

    @extend_schema(
        summary="Delete tenants and everything in them",
        description="``deleted`` counts those that are gone, ``runs`` are the background runs of "
                    "the large ones, one each, and ``failed`` says what was not deleted and why.",
        request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        """POST {ids:[...]} → delete each tenant and everything it owns. Each
        on its own: one that can't be deleted does not keep the others."""
        from jobs.runs import KeyReused, QueueDown
        from jobs.runs_api import run_json

        ids = bulk_ids(request)
        rows = list(self.get_queryset().filter(pk__in=ids))
        refused = self._refused(rows)
        if rows and len(refused) == len(rows):
            raise PermissionDenied(f"{self._why(refused)} Nothing was deleted.")
        # The one they are in last.
        here = _get_active_tenant(request)
        rows.sort(key=lambda t: here is not None and t.pk == here.pk)
        end = time.monotonic() + TENANTS_AT_ONCE_SECONDS
        deleted, started, failed = 0, [], []
        for tenant in rows:
            if tenant in refused:
                failed.append({"id": str(tenant.pk), "name": tenant.name,
                               "detail": self._why([tenant])})
                continue
            try:
                run = self._delete(request, tenant, now=time.monotonic() < end)
            except QueueDown:
                why = NO_QUEUE_TO_DELETE
            except KeyReused:
                why = "This Idempotency-Key was already used."
            except tenant_lock.BeingDeleted:
                why = "It is already being deleted."
            except (ProtectedError, DatabaseError) as exc:
                why = public_error(exc, fallback="It could not be deleted. The details are in "
                                                 "the server log.")
            else:
                if run is None:
                    deleted += 1
                else:
                    started.append(run_json(run, request))
                continue
            failed.append({"id": str(tenant.pk), "name": tenant.name, "detail": why})
        return Response({"deleted": deleted, "runs": started, "failed": failed})

    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        """POST {ids:[...], fields:{group_id?, is_active?}} → 200.

        Only ``group`` and active status are bulk-editable - name/slug are the
        tenant's identity (unique per org) and never make sense to set en masse.
        """
        ids = bulk_ids(request)
        fields = request.data.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValidationError({"fields": "Provide at least one field to update."})

        updates = {k: fields[k] for k in ("group_id", "is_active") if k in fields}
        if not updates:
            raise ValidationError({"fields": "No editable fields provided."})
        # As the edit form's PATCH reads them (#350): "false" is false, not
        # a truthy string.
        updates = clean_bulk_updates(self, updates).updates
        if "group_id" in updates:
            gid = updates["group_id"]
            if gid and not TenantGroup.objects.filter(pk=gid).exists():
                raise ValidationError({"group_id": "Tenant group not found."})
            updates["group_id"] = gid or None  # None clears the group

        qs = self.get_queryset().filter(pk__in=ids)
        with transaction.atomic():
            rows = list(qs)
            refused = self._refused(rows)
            if refused:
                raise PermissionDenied(f"{self._why(refused)} Nothing was changed.")
            for tenant in rows:
                if tenant.deleting_at:
                    raise tenant_lock.BeingDeleted(tenant)
            updated = qs.filter(deleting_at=None).update(**updates)
            self._still_allowed(Tenant.objects.filter(pk__in=[t.pk for t in rows]), "change")
            log_bulk_update(rows, updates)
        return Response({"updated": updated}, status=drf_status.HTTP_200_OK)


class _IpCatalogViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    """Shared CRUD for the Status / IPRole per-tenant catalogs.

    Handles slug autogen (from name when omitted), per-tenant slug uniqueness,
    search, and a ``usage_count`` annotation (IPs referencing the row). The
    list action serves a light picker shape on ``?picker=1``.
    """

    pagination_class = _PickerPagination
    picker_serializer_class = None
    # Single reverse relation to count for usage_count; None = let the serializer
    # sum across many relations (Status references 13 models, not just ips).
    usage_relation = "ips"

    def get_serializer_class(self):
        if (self.action == "list" and self.request
                and self.request.query_params.get("picker") == "1"):
            return self.picker_serializer_class
        return self.serializer_class

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            search = self.request.query_params.get("search", "").strip()
            if search:
                qs = qs.filter(name__icontains=search) | qs.filter(description__icontains=search) | qs.filter(cf_text_q(qs.model, search))
        if self.usage_relation:
            qs = qs.annotate(usage_count_annotated=_visible_n(self, self.usage_relation))
        return qs

    def _prepare(self, serializer):
        tenant = self._tenant_or_403()
        check_name_and_slug(
            serializer, tenant, self.queryset.model,
            message="A row with this name already exists.",
        )
        return tenant

    def perform_create(self, serializer):
        tenant = self._prepare(serializer)
        self._after_save(serializer.save(
            tenant=tenant,
            **self._site_default_kwargs(serializer, field_name="owning_site"),
        ))

    def perform_update(self, serializer):
        self._prepare(serializer)
        self._after_save(serializer.save())

    def _after_save(self, obj):
        pass


def _status_usage_expr(request):
    """Sum of every relation StatusSerializer counts, as correlated subqueries,
    so a list of N statuses is one statement instead of 14 COUNT(*) per row.
    Each counts the rows the reader may view (#438)."""
    from django.db.models import Value

    from .serializers import StatusSerializer

    expr = Value(0)
    for rn in StatusSerializer._USAGE_RELS:
        expr = expr + related_count_expr(request, Status, rn)
    return expr


class StatusViewSet(_IpCatalogViewSet):
    queryset = Status.objects.all().order_by("weight", NATURAL_NAME)
    serializer_class = StatusSerializer
    picker_serializer_class = StatusPickerSerializer
    # usage spans 13 models - the serializer sums them (no single-relation count).
    usage_relation = None

    def get_queryset(self):
        qs = super().get_queryset()
        # Per-object-type picker: ?available_to=device → statuses usable on devices.
        if self.request:
            avail = self.request.query_params.get("available_to")
            if avail:
                qs = qs.filter(available_to__contains=[avail])
        if self.action == "list" and self.get_serializer_class() is self.picker_serializer_class:
            # The picker shape has no usage count: don't pay 18 counts per
            # status for it (#531).
            return qs
        return qs.annotate(usage_count_annotated=_status_usage_expr(self.request))

    def _after_save(self, obj):
        # At most one default status per (tenant, object-type): strip each slug
        # in this row's default_for from every other row's default_for.
        if obj.default_for:
            for other in Status.objects.filter(tenant=obj.tenant).exclude(pk=obj.pk):
                pruned = [s for s in (other.default_for or []) if s not in obj.default_for]
                if pruned != (other.default_for or []):
                    other.default_for = pruned
                    other.save(update_fields=["default_for"])


class IPRoleViewSet(_IpCatalogViewSet):
    queryset = IPRole.objects.all().order_by("weight", NATURAL_NAME)
    serializer_class = IPRoleSerializer
    picker_serializer_class = IPRolePickerSerializer

    def _after_save(self, obj):
        # At most one gateway role per tenant.
        if obj.is_gateway:
            IPRole.objects.filter(tenant=obj.tenant, is_gateway=True).exclude(
                pk=obj.pk
            ).update(is_gateway=False)


class PrefixRoleViewSet(_IpCatalogViewSet):
    """What a site's address blocks are for (docs/features/prefix-crud.md). Global
    or local to a site; a prefix carries a global role or one of its own
    site's."""

    queryset = PrefixRole.objects.all().order_by("weight", NATURAL_NAME)
    serializer_class = PrefixRoleSerializer
    picker_serializer_class = PrefixRolePickerSerializer
    usage_relation = "prefixes"

    # ``?usable_at=<site>`` (CatalogLocalityMixin): what a prefix at that
    # site may carry - the prefix form's picker.

    def perform_update(self, serializer):
        obj = serializer.instance
        site = serializer.validated_data.get("owning_site", obj.owning_site)
        if "owning_site" in serializer.validated_data and site is not None:
            self.check_locality_change(obj, site)
        super().perform_update(serializer)

    def check_locality_change(self, obj, site) -> None:
        """A role local to a site labels only that site's prefixes: moving
        it to a site is refused while prefixes elsewhere carry it."""
        if site is None:
            return
        elsewhere = Prefix.objects.filter(role=obj).exclude(site_id=site.pk).count()
        if elsewhere:
            raise ValidationError({"site_id": (
                f"{elsewhere} prefix{'es' if elsewhere != 1 else ''} at other sites "
                f"carry {obj.name}.")})


class ZoneViewSet(_IpCatalogViewSet):
    """Security zones (zone-based firewalling). Zero pre-filled - users
    define their own zone catalog; VLANs link to zones via ``VLAN.zone``."""

    queryset = Zone.objects.all().order_by("weight", NATURAL_NAME)
    serializer_class = ZoneSerializer
    picker_serializer_class = ZonePickerSerializer
    usage_relation = "vlans"


class ManufacturerViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    queryset = Manufacturer.objects.all().order_by(NATURAL_NAME)
    serializer_class = ManufacturerSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return ManufacturerMiniSerializer
        return ManufacturerSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        # distinct=True on both: two Counts over different relations in one
        # annotate() join-multiply each other without it (Django fan-out).
        return qs.prefetch_related(TAGS).annotate(
            device_type_count_annotated=_visible_n(self, "device_types"),
            module_type_count_annotated=_visible_n(self, "module_types"),
        )

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, Manufacturer, message="A manufacturer with this name already exists.")

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant, **self._site_default_kwargs(serializer, field_name="owning_site"))

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.device_types.count()
        if n:
            return Response(
                {"detail": f"{n} device type{'s' if n != 1 else ''} use this "
                           "manufacturer - reassign or delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


def _check_unique_name(model, serializer, tenant, noun):
    name = serializer.validated_data.get("name") or (
        serializer.instance.name if serializer.instance else ""
    )
    clash = model.objects.filter(tenant=tenant, name=name)
    if serializer.instance is not None:
        clash = clash.exclude(pk=serializer.instance.pk)
    if clash.exists():
        raise ValidationError({"name": f"A {noun} with this name already exists."})


class DeviceTypeViewSet(DeviceTypeCopyMixin, CatalogLocalityMixin, CloneableMixin,
                        TenantScopedViewSet):
    queryset = (
        DeviceType.objects.select_related("manufacturer", "platform").prefetch_related(TAGS).all().order_by(NATURAL_NAME)
    )
    serializer_class = DeviceTypeSerializer
    pagination_class = StandardPagination
    # Model name is the identity; carry the physical spec. Faceplate/images are
    # not copied (rebuilt on the new type).
    clone_fields = (
        "manufacturer", "u_height", "rack_width", "is_full_depth", "airflow",
        "cooling_method", "heat_output_w",
        "weight", "weight_unit", "subdevice_role", "exclude_from_utilization",
        "width_mm", "height_mm", "depth_mm", "din_profiles", "din_rail_mm",
        "camera", "ups", "description",
        "release_date", "end_of_sale", "end_of_security_updates",
        "end_of_support", "lifecycle_url",
    )

    # Importing a bundle creates a device type, so it demands `add`; replacing
    # one that already exists is a change and checked separately. Bulk delete
    # must demand `delete` - the @action default is `change`, which would let a
    # read/write-but-not-delete editor empty the catalog. Reimporting images
    # rewrites existing rows' image fields - `change`, pinned explicitly so the
    # row restriction below scopes the batch the same way.
    # The library import checks add on each kind it creates (device, module,
    # rack type), so the endpoint itself only asks to see the catalog.
    rbac_action_map = {
        "import_bundle": "add",
        "bulk_delete": "delete",
        "reimport_images": "change",
        "import_yaml": "view",
        "import_folder": "view",
        **COPY_RBAC_ACTIONS,
    }

    @action(detail=True, methods=["get"], url_path="library-export")
    def library_export(self, request, pk=None):
        """This device type as a portable bundle - templates, faceplate,
        photo-port markers, inventory templates and bound SNMP sensors.

        The point of the device library: the work of teaching Danbyte a piece of
        hardware is model knowledge, identical for everyone who owns the box, so
        it should move as a file instead of being redone. Carries no credentials
        (see ``api/device_library.py``).

        ``?include_photos=1`` carries the front and rear photos as base64. Off
        by default, so a plain export stays the small text file it always was.
        """
        from .device_library import export_bundle

        include = str(request.query_params.get("include_photos", "")).lower() in (
            "1", "true", "yes",
        )
        return Response(export_bundle(self.get_object(), include_photos=include))

    @action(detail=False, methods=["post"], url_path="import-bundle")
    def import_bundle(self, request):
        """Create or update a device type from a bundle.

        ``?dry_run=1`` reports what would happen and writes nothing - importing
        a stranger's file should never be a blind action. ``?replace=1`` is
        required to touch a type that already exists here, and additionally
        demands `change`.
        """
        from auth_api import rbac

        from .device_library import BundleError, import_bundle as run_import

        tenant = self._tenant_or_403()
        flag = lambda k: str(  # noqa: E731 - tiny local reader
            request.query_params.get(k, "")
        ).lower() in ("1", "true", "yes")
        replace, dry_run = flag("replace"), flag("dry_run")
        if replace and not (
            request.user.is_superuser
            or rbac.has_action(request.user, tenant, "devicetype", "change")
        ):
            raise PermissionDenied(
                "Replacing an existing device type needs change access; import "
                "without replace to add only what's new."
            )
        try:
            return Response(
                run_import(
                    request.data, tenant, replace=replace, dry_run=dry_run,
                    owning_site=self._import_owning_site(request, tenant),
                )
            )
        except BundleError as exc:
            raise ValidationError({"detail": str(exc)}) from exc

    def _import_owning_site(self, request, tenant):
        """Under enhanced site separation, a site-scoped importer's new device
        types (and any manufacturers minted along the way) are LOCAL to their
        site - the raw import path skips the post-save guard, so resolve the
        one editable site here (or fail if their scope spans several)."""
        from .devicetype_import import import_owning_site

        return import_owning_site(request.user, tenant)

    def _run_dict(self, run):
        return {
            "id": str(run.id),
            "kind": run.kind,
            "source_url": run.source_url,
            "status": run.status,
            "progress": run.progress or {},
            "failures": run.failures or [],
            "options": run.options or {},
            "error": run.error,
            "created_at": run.created_at.isoformat(),
            "finished_at": run.finished_at.isoformat()
            if run.finished_at else None,
        }

    @action(detail=True, methods=["post"], url_path="sync-devices")
    def sync_devices(self, request, pk=None):
        """Push this type's component templates at every device built from it.

        ``apply=false`` (default) → what would change, per device, without
        touching anything. ``apply=true`` → queue a background run and return
        it; poll the existing ``import-runs/<id>`` endpoint for progress.

        ``remove_extra=true`` also deletes components the type no longer
        defines - destructive (it cascades cabling and IP links), which is why
        the preview counts the interfaces that carry addresses.
        """
        from auth_api import rbac

        from .devicetype_sync_tasks import enqueue_component_sync, preview_sync

        dt = self.get_object()
        tenant = self._tenant_or_403()
        # Changing a type's fleet is a device-level act, so it takes the device
        # verb; per-device grants are re-checked again inside the job.
        if not rbac.has_action(request.user, tenant, "device", "change"):
            return Response(
                {"detail": "device.change required."},
                status=drf_status.HTTP_403_FORBIDDEN,
            )
        if not bool(request.data.get("apply")):
            return Response(
                {"applied": False, **preview_sync(dt, request.user, tenant)}
            )
        run = enqueue_component_sync(
            dt,
            remove_extra=bool(request.data.get("remove_extra")),
            user=request.user,
        )
        return Response(
            {"applied": True, "run": self._run_dict(run)},
            status=drf_status.HTTP_202_ACCEPTED,
        )

    @action(detail=False, methods=["post"], url_path="import-folder")
    def import_folder(self, request):
        """Start a BACKGROUND import of a whole devicetype-library folder - a
        manufacturer, or the entire device-types dir (thousands of files).

        Body: {"url": "<github /tree/ folder url>", "stack_positions": bool}.
        Returns the run so the client can poll ``import-runs/<id>/``. The
        synchronous ``import-yaml`` handles small pastes; this handles bulk."""
        from .devicetype_import import allowed_kinds, is_github_dir
        from .devicetype_import_tasks import enqueue_devicetype_import

        tenant = self._tenant_or_403()
        if not allowed_kinds(request.user, tenant):
            raise PermissionDenied("You can't add device, module or rack types.")
        url = str((request.data or {}).get("url") or "").strip()
        if not is_github_dir(url):
            return Response(
                {"detail": "Provide a GitHub folder (/tree/) URL."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        owning_site = self._import_owning_site(request, tenant)
        run = enqueue_devicetype_import(
            tenant, url,
            stack=bool((request.data or {}).get("stack_positions")),
            owning_site=owning_site, user=request.user,
        )
        return Response(
            self._run_dict(run), status=drf_status.HTTP_201_CREATED
        )

    @action(
        detail=False, methods=["get"],
        url_path=r"import-runs/(?P<run_id>[0-9a-f-]+)",
    )
    def import_run(self, request, run_id=None):
        """Poll one background import run (tenant-scoped)."""
        from .models import DeviceTypeImportRun

        tenant = self._tenant_or_403()
        run = DeviceTypeImportRun.objects.filter(
            id=run_id, tenant=tenant
        ).first()
        if run is None:
            return Response(status=drf_status.HTTP_404_NOT_FOUND)
        return Response(self._run_dict(run))

    @action(detail=False, methods=["post"], url_path="import-yaml")
    def import_yaml(self, request):
        """Import device types from NetBox devicetype-library YAML.

        Body: {"items": ["<yaml or github url>", …], "stack_positions": bool}.
        Each item is a raw YAML document, a URL to one (github.com blob links
        convert to raw automatically), or a github.com ``/tree/`` **folder**
        URL - expanded to every .yaml under it (one manufacturer, or the whole
        device-types dir, capped for this synchronous path). Returns one report
        per file; content problems never abort the batch.
        """
        from core import safe_yaml

        with safe_yaml.together():
            return self._import_yaml(request)

    def _import_yaml(self, request):
        from core.ssrf import SSRFError, safe_get

        from .devicetype_import import (
            allowed_kinds, expand_github_dir, import_yaml_auto, is_github_dir, to_raw_url,
        )

        # A GitHub /tree/ directory URL fetched as-is returns HTML, not YAML.
        # This is a synchronous request, so it can only fetch so many files
        # before the proxy times out - a whole-library import (thousands) needs
        # the background path, not this one.
        SYNC_FILE_CAP = 200

        tenant = self._tenant_or_403()
        # Each file needs add on what it creates (a rack-type file, rack
        # types); nothing is fetched for a caller who may add none of them.
        allowed = allowed_kinds(request.user, tenant)
        if not allowed:
            raise PermissionDenied("You can't add device, module or rack types.")
        body = request.data or {}
        items = body.get("items")
        if not isinstance(items, list) or not items or len(items) > 100:
            return Response(
                {"detail": "items must be a non-empty list (max 100)."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        stack = bool(body.get("stack_positions"))

        # Expand any directory (tree) URLs into their individual YAML files
        # up front, so "paste a folder link" and "a whole vendor" just work.
        expanded: list[str] = []
        for item in items:
            text = str(item or "").strip()
            if is_github_dir(text):
                try:
                    files = expand_github_dir(text, safe_get)
                except SSRFError as exc:
                    return Response(
                        {"detail": f"Refused: {exc}"},
                        status=drf_status.HTTP_400_BAD_REQUEST,
                    )
                except Exception as exc:  # noqa: BLE001
                    reason = public_error(exc, "see the server log", expected=NETWORK_ERRORS)
                    return Response(
                        {"detail": f"Couldn't list that folder: {reason}"},
                        status=drf_status.HTTP_400_BAD_REQUEST,
                    )
                if not files:
                    return Response(
                        {"detail": "That folder has no .yaml device types."},
                        status=drf_status.HTTP_400_BAD_REQUEST,
                    )
                expanded.extend(files)
            else:
                expanded.append(text)
        if len(expanded) > SYNC_FILE_CAP:
            return Response(
                {"detail": (
                    f"That expands to {len(expanded)} files - over the "
                    f"{SYNC_FILE_CAP} this import handles at once. Pick a "
                    "narrower folder (e.g. one manufacturer)."
                )},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        items = expanded

        owning_site = self._import_owning_site(request, tenant)

        results = []
        for item in items:
            text = str(item or "").strip()
            if text.startswith(("http://", "https://")):
                url = to_raw_url(text)
                try:
                    # SSRF-guarded fetch (validates the host is public + pins
                    # the connection + no redirects) - a tenant user must not
                    # be able to make the server read cloud metadata / internal
                    # services via an import URL.
                    resp = safe_get(url, timeout=10)
                    resp.raise_for_status()
                    text = resp.text
                    stripped = text.lstrip()
                    if stripped[:1] == "<" or stripped[:9].lower() == "<!doctype":
                        results.append({
                            "ok": False, "name": url, "id": None,
                            "created": {}, "skipped": [],
                            "error": "Got an HTML page, not YAML - link to a "
                            "raw .yaml file or a folder (tree) URL.",
                            "kind": "device-type",
                        })
                        continue
                except SSRFError as exc:
                    results.append({
                        "ok": False, "name": url, "id": None, "created": {},
                        "skipped": [], "error": f"Refused: {exc}",
                        "kind": "device-type",
                    })
                    continue
                except Exception as exc:  # noqa: BLE001 - report, don't abort
                    reason = public_error(exc, "see the server log", expected=NETWORK_ERRORS)
                    results.append({
                        "ok": False, "name": url, "id": None, "created": {},
                        "skipped": [], "error": f"Fetch failed: {reason}",
                        "kind": "device-type",
                    })
                    continue
            results.append(
                import_yaml_auto(
                    tenant, text, stack_positions=stack, owning_site=owning_site,
                    allowed=allowed,
                )
            )
        return Response({"results": results})

    @action(detail=False, methods=["post"], url_path="reimport-images")
    def reimport_images(self, request):
        """Re-download elevation images for EXISTING device types - the
        recovery tool for a lost/corrupt media folder (the DB rows survived,
        the files didn't). Matches each in-scope type against a
        devicetype-library-layout repo and touches nothing but the two image
        fields; no types are created.

        Body: ``{"repo": "<owner/name | github.com URL | https base>"}`` -
        blank uses Danbyte's device-library fork. ``?dry_run=1`` (bundle-import
        convention; a body flag works too) classifies without downloading:
        ``matched`` / ``no_match`` / ``skipped_has_images``. Default apply is
        fill-gaps-only - a face is written only when its field is empty or the
        file is missing from storage; ``?overwrite=1`` replaces intact images
        too. Catalogs over the sync cap run in the background instead (202 +
        ``{"run": …}``, poll ``import-runs/<id>/``).

        The batch is the ``change``-restricted queryset (tenant + row
        constraints, same discipline as ``bulk_delete``); airgapped
        deployments get a clean 409 before any outbound attempt."""
        from .devicetype_import import (
            DEFAULT_REIMPORT_REPO,
            REIMPORT_SYNC_CAP,
            airgap_refusal,
            elevation_image_base,
            reimport_images_for_type,
            repo_image_inventory,
            summarize_reimport,
        )
        from .devicetype_import_tasks import enqueue_devicetype_image_reimport

        tenant = self._tenant_or_403()
        refusal = airgap_refusal()
        if refusal:
            return Response(
                {"detail": refusal}, status=drf_status.HTTP_409_CONFLICT
            )

        body = request.data or {}

        def flag(k):
            v = request.query_params.get(k)
            if v is None:
                v = body.get(k)
            if isinstance(v, bool):
                return v
            return str(v or "").lower() in ("1", "true", "yes")

        dry_run, overwrite = flag("dry_run"), flag("overwrite")
        repo = str(body.get("repo") or "").strip() or DEFAULT_REIMPORT_REPO
        try:
            image_base = elevation_image_base(repo)
        except ValueError as exc:
            return Response(
                {"detail": str(exc)}, status=drf_status.HTTP_400_BAD_REQUEST
            )

        qs = (
            self.get_queryset()
            .select_related("manufacturer")
            .order_by("name")
        )
        if qs.count() > REIMPORT_SYNC_CAP:
            run = enqueue_devicetype_image_reimport(
                tenant, image_base, overwrite=overwrite, dry_run=dry_run,
                user=request.user,
            )
            return Response(
                {"run": self._run_dict(run)},
                status=drf_status.HTTP_202_ACCEPTED,
            )

        # One repo listing (two requests) up front; None falls back to probes.
        inventory = repo_image_inventory(image_base)
        results = [
            reimport_images_for_type(
                dt, image_base, overwrite=overwrite, apply=not dry_run,
                inventory=inventory,
            )
            for dt in qs
        ]
        return Response({
            "dry_run": dry_run,
            "overwrite": overwrite,
            "repo": image_base,
            "results": results,
            "totals": summarize_reimport(results),
        })

    def get_serializer_class(self):
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return DeviceTypeMiniSerializer
        return DeviceTypeSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = (qs.filter(name__icontains=s) | qs.filter(model__icontains=s)
                      | qs.filter(part_number__icontains=s)) | qs.filter(cf_text_q(qs.model, s))
            mfr = self.request.query_params.get("manufacturer")
            if mfr:
                qs = qs.filter(manufacturer_id=mfr)
            plat = self.request.query_params.get("platform")
            if plat:
                qs = qs.filter(platform_id=plat)
            lc = self.request.query_params.get("lifecycle")
            if lc:
                qs = _apply_lifecycle_filter(qs, lc)
            # ?tag=<slug>, repeatable, AND semantics - the shared helper, so
            # this behaves like every other tag rail in the app.
            qs = apply_tag_filter(qs, self.request)
            # Rack elevations only look right when a type has artwork, so
            # "which of these are drawable" is a real thing to filter on.
            imagery = self.request.query_params.get("imagery")
            if imagery == "front":
                qs = qs.exclude(front_image="")
            elif imagery == "rear":
                qs = qs.exclude(rear_image="")
            elif imagery == "both":
                qs = qs.exclude(front_image="").exclude(rear_image="")
            elif imagery == "none":
                qs = qs.filter(front_image="", rear_image="")
            elif imagery == "faceplate":
                # A drawn faceplate, not a photo - what the port map renders.
                qs = qs.exclude(faceplate=None).exclude(faceplate={})
            # Types that mount on a DIN rail of this profile: a station's
            # "Add module" offers the ones its rail takes (#570).
            profile = self.request.query_params.get("din_profile")
            if profile:
                from .model_pack import DIN_PROFILES

                if profile not in DIN_PROFILES:
                    raise ValidationError({"din_profile": f"One of {', '.join(DIN_PROFILES)}."})
                qs = qs.filter(din_profiles__contains=[profile])
        return qs.annotate(device_count_annotated=_visible_n(self, "device"))

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        _check_unique_name(DeviceType, serializer, tenant, "device type")
        serializer.save(tenant=tenant, **self._site_default_kwargs(serializer, field_name="owning_site"))

    def perform_update(self, serializer):
        _check_unique_name(DeviceType, serializer, self._tenant_or_403(), "device type")
        serializer.save()

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        """POST {ids: [...]} → ``{"deleted": n}``.

        The submitted ids are never trusted: the selection is re-derived from
        ``get_queryset()``, which is tenant-filtered and then row-restricted for
        the *delete* action (``rbac_action_map`` above). An id from another
        tenant - or, with enhanced site separation on, a global entry or one
        local to a site outside the caller's grant - simply falls out of the
        set rather than being deleted.

        ``n`` counts DEVICE TYPES, not the cascade. A type drags its component
        templates (interfaces, ports, bays…) with it, so the total returned by
        ``qs.delete()`` would report a single 48-port switch type as "49
        deleted". Devices are NOT deleted - ``Device.device_type`` is
        SET_NULL, so they keep running and lose their type reference; the UI
        warns about that before it calls this.
        """
        ids = bulk_ids(request, MAX_IDS)
        from audit.bulk import log_device_type_deletes
        from audit.context import suspended

        with transaction.atomic():
            rows = list(self.get_queryset().filter(pk__in=ids))
            # One change-log entry per type, carrying the templates it had, is
            # written here; the cascade itself runs with the audit suspended.
            # Letting post_delete log every port template made 800 library
            # types tens of thousands of inserts and outran the worker (#178).
            log_device_type_deletes(rows)
            with suspended():
                DeviceType.objects.filter(pk__in=[r.pk for r in rows]).delete()
        return Response({"deleted": len(rows)}, status=drf_status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="images",
            parser_classes=[MultiPartParser, FormParser])
    def images(self, request, pk=None):
        """Upload / clear the front & rear rack-face images (multipart). Send a
        `front_image` / `rear_image` file to set, or `clear_front=1` /
        `clear_rear=1` to remove. Rendered in rack elevations."""
        from .images import downscale_image

        dt = self.get_object()
        # Oversized photos are downscaled on the way in (aspect preserved,
        # EXIF orientation applied) - the renders never need more than the
        # cap, and a 4000px phone photo would ship to every viewer.
        if "front_image" in request.FILES:
            dt.front_image = downscale_image(request.FILES["front_image"])
        if "rear_image" in request.FILES:
            dt.rear_image = downscale_image(request.FILES["rear_image"])
        if "iso_image" in request.FILES:
            dt.iso_image = downscale_image(request.FILES["iso_image"])
        if request.data.get("clear_front"):
            dt.front_image = None
        if request.data.get("clear_rear"):
            dt.rear_image = None
        if request.data.get("clear_iso"):
            dt.iso_image = None
        # A face set or cleared by hand is no longer the generated one
        # (api.model_studio): generating again asks before replacing it.
        from .model_studio import FACES, forget

        forget(dt, *(f for f in FACES
                     if f"{f}_image" in request.FILES or request.data.get(f"clear_{f}")))
        # A new or cleared photo's guides no longer stand where the old one's
        # did (#277); a resize below keeps them, being the same picture.
        from .face_ports import drop_calibration

        for face in ("front", "rear"):
            if f"{face}_image" in request.FILES or request.data.get(f"clear_{face}"):
                dt.image_ports = drop_calibration(dt.image_ports, face)
        # In-place shrink of a stored face: `resize_front=1200` re-encodes the
        # existing file to at most that many pixels on the longest edge,
        # aspect preserved - the visible knob behind the automatic upload cap.
        import os as _os

        from django.core.files import File

        for face in ("front", "rear", "iso"):
            raw = request.data.get(f"resize_{face}")
            if not raw:
                continue
            try:
                cap = int(raw)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Resize takes a pixel count."}, status=400
                )
            cap = max(200, min(4000, cap))
            field = getattr(dt, f"{face}_image")
            if not field or not field.name:
                return Response(
                    {"detail": f"No {face} image to resize."}, status=400
                )
            name = _os.path.basename(field.name)
            with field.open("rb") as fh:
                wrapper = File(fh, name=name)
                shrunk = downscale_image(wrapper, max_edge=cap)
            # Identity, not type: the helper hands back the wrapper itself
            # when the image is already within the cap (nothing to store).
            if shrunk is not wrapper:
                field.save(name, shrunk, save=False)
        dt.save()
        return Response(DeviceTypeSerializer(dt, context={"request": request}).data)

    @extend_schema(
        request={"multipart/form-data": {"type": "object", "properties": {
            "file": {"type": "string", "format": "binary"},
            "fit": {"type": "string"}, "up": {"type": "string"},
            "front": {"type": "string"},
        }}},
        responses={200: OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get", "post", "delete"], url_path="model",
            parser_classes=[MultiPartParser, FormParser])
    def model_file(self, request, pk=None):
        """The type's 3D model (binary glTF, api.model_3d). GET downloads it
        (``model/gltf-binary``, as an attachment); POST a multipart ``file``
        to set or replace it, with optional ``fit`` / ``up`` / ``front``;
        DELETE removes it. Reading needs view on the type, writing change."""
        from . import model_3d

        dt = self.get_object()
        out = model_3d.handle(request, dt, slugify(dt.name) or "model")
        return model_3d.respond(
            out, DeviceTypeSerializer(dt, context=self.get_serializer_context()).data
        )

    @extend_schema(
        request={"multipart/form-data": {"type": "object", "properties": {
            "file": {"type": "string", "format": "binary"},
        }}},
        responses={200: OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get", "post", "delete"], url_path="model-far",
            parser_classes=[MultiPartParser, FormParser])
    def model_far_file(self, request, pk=None):
        """The type's far-distance 3D model (api.model_3d), drawn instead of
        the full one from afar. GET / POST ``file`` / DELETE, as ``model/``;
        it needs the full model first."""
        from . import model_3d

        dt = self.get_object()
        out = model_3d.handle(request, dt, slugify(dt.name) or "model", far=True)
        return model_3d.respond(
            out, DeviceTypeSerializer(dt, context=self.get_serializer_context()).data
        )

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="model-generated")
    def model_generated(self, request, pk=None):
        """The 3D model Danbyte generates for a type without one (#544,
        api.model_generated): its layout, which the browser builds the model
        from. 404 when the type has a model, or a face photo of its own."""
        from django.http import Http404

        from . import model_generated

        dt = self.get_object()
        if not model_generated.generates(dt):
            raise Http404("The type draws its own model or photo.")
        return model_generated.respond(request, dt)

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get", "post"], url_path="studio",
            parser_classes=[MultiPartParser, FormParser])
    def studio(self, request, pk=None):
        """Images generated from the type's 3D model (api.model_studio). GET
        is what the browser renders from; POST stores what it rendered -
        ``front_image`` / ``rear_image`` / ``iso_image`` files with
        ``image_ports`` / ``image_leds`` JSON and the ``token`` - keeping
        anything made by hand unless ``overwrite`` names it. Reading needs
        view on the type, writing change."""
        from . import model_studio

        dt = self.get_object()
        if request.method == "GET":
            return Response(model_studio.type_payload(
                dt, request.user, self._tenant_or_403()))
        with transaction.atomic():
            out = model_studio.store(dt, request)
        return Response({**out, "device_type": DeviceTypeSerializer(
            dt, context=self.get_serializer_context()).data})

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get", "put"], url_path="model-ports")
    def model_ports(self, request, pk=None):
        """The ports mapped onto the type's 3D model (api.model_ports). PUT
        ``{version, model_ports}`` saves the editor's whole mapping at once;
        a stale version answers 409. Reading needs view on the type, writing
        change."""
        from . import model_ports

        return model_ports.handle(request, self.get_object())


def _region_and_descendant_ids(region_id):
    """All region ids in the subtree rooted at ``region_id`` (inclusive).

    Region is a plain self-referential adjacency list (no MPTT / tree-queries),
    so we walk ``children`` breadth-first in Python - one query per tree depth,
    which is cheap for the handful of levels a region tree ever has. Returns an
    empty list if the region id is unknown, so the caller's ``__in`` filter
    matches nothing rather than everything.
    """
    from .models import Region

    root_ids = list(Region.objects.filter(id=region_id).values_list("id", flat=True))
    if not root_ids:
        return []
    ids = list(root_ids)
    frontier = list(root_ids)
    while frontier:
        children = list(
            Region.objects.filter(parent_id__in=frontier)
            .exclude(id__in=ids)  # cycle guard (clean() prevents these, be safe)
            .values_list("id", flat=True)
        )
        if not children:
            break
        ids.extend(children)
        frontier = children
    return ids


# Moved to api.port_state (#248); the old name stays for its importers.
_cable_state = cable_state


# Every relation an IPAddressSerializer row reads, for the device and
# interface IP tabs - without them each row lazy-loads about ten objects.
ASSIGNED_IP_RELATED = (
    "status", "role", "site",
    "assigned_device", "assigned_interface__device",
    "assigned_vm__status", "assigned_vm_interface__vm",
    "prefix__vlan__zone", "prefix__vrf", "prefix__site",
    "switch", "switch_interface__device__virtual_chassis",
)


def _prtg_state(obj) -> tuple:
    """What a save must compare to know the PRTG plan changed."""
    return (obj.prtg_sync or "inherit", obj.prtg_host or "")


def _plan_prtg_on_save(obj, before: tuple) -> None:
    """A device's or VM's PRTG setting or host changed: plan it for PRTG now
    (and, with Apply automatically on, queue the apply) instead of at the
    next pass. What happened rides back on the response as ``prtg_plan``."""
    if _prtg_state(obj) == before:
        return
    from prtg.provision import plan_after_save

    obj._prtg_plan = plan_after_save(obj)


def _prtg_delete_args(request) -> tuple[str, bool]:
    """``prtg`` (``keep``, ``remove``, ``pause``) and ``prtg_force`` of a
    delete: the query string, or the bulk call's JSON body."""
    from prtg.retire import KEEP, MODES

    body = request.data if isinstance(getattr(request, "data", None), dict) else {}
    mode = str(request.query_params.get("prtg") or body.get("prtg") or KEEP).strip().lower()
    if mode not in MODES:
        raise ValidationError({"prtg": "keep, remove or pause."})
    raw = request.query_params.get("prtg_force", body.get("prtg_force"))
    force = str(raw).strip().lower() in ("1", "true", "yes") if raw is not None else False
    return mode, force


class PrtgCleanupDeleteMixin(SafeBulkDeleteMixin):
    """Single and bulk delete of devices and VMs with ``?prtg=remove|pause``
    (:mod:`prtg.retire`): the PRTG side runs first - inline, or queued when
    PRTG is slow - and the Danbyte delete proceeds whatever PRTG answered.
    A bulk dry run carries ``prtg``: what the rows have in PRTG."""

    rbac_action_map = {"bulk_delete": "delete"}
    _prtg_mode = ("keep", False)
    _prtg_results: list = []

    def _prtg_check(self, request) -> tuple[str, bool]:
        from prtg.retire import KEEP, can_write

        mode, force = _prtg_delete_args(request)
        if mode != KEEP and not can_write(request.user, _get_active_tenant(request)):
            raise PermissionDenied("Changing PRTG needs the change permission on PRTG device links.")
        return mode, force

    def _prtg_cleanup(self, rows) -> list:
        from prtg.retire import KEEP, cleanup_before_delete

        mode, force = self._prtg_mode
        if mode == KEEP or not rows:
            return []
        return cleanup_before_delete(rows, mode, force=force, user=self.request.user)

    def destroy(self, request, *args, **kwargs):
        mode, force = self._prtg_check(request)
        if mode == "keep":
            return super().destroy(request, *args, **kwargs)
        from django.db.models.deletion import ProtectedError

        instance = self.get_object()
        try:
            # A delete the database refuses must not touch PRTG first.
            self.bulk_collect_into(self.bulk_collector(), [instance])
        except ProtectedError:
            return super().destroy(request, *args, **kwargs)
        self._prtg_mode = (mode, force)
        results = self._prtg_cleanup([instance])
        self.perform_destroy(instance)
        return Response({"prtg": results}, status=drf_status.HTTP_200_OK)

    def bulk_destroy(self, rows) -> None:
        self._prtg_results = self._prtg_cleanup(rows)
        super().bulk_destroy(rows)

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        self._prtg_mode = self._prtg_check(request)
        self._prtg_results = []
        response = super().bulk_delete(request)
        data = response.data
        if data.get("dry_run"):
            from prtg.retire import can_write, summary

            ids = bulk_ids(request, MAX_IDS)
            tenant = _get_active_tenant(request)
            rows = list(self.get_queryset().filter(pk__in=ids))
            if can_write(request.user, tenant):
                data["prtg"] = summary(rows)
        else:
            data["prtg_results"] = self._prtg_results
        return response


#: Device ids one ``/api/devices/port-utilization/?ids=`` may name: 100 UUIDs
#: keep the URL under the request-line limit. The Devices page uses the same.
PORT_UTIL_MAX_IDS = 100


def _device_rows(*, one: bool = False, counts: bool = False):
    """The device viewset's base queryset.

    ``one`` reads a single device - the detail read and every one-device
    route under it (its tabs' endpoints, a write), without an order. ``counts``
    adds the stack and every tab count (api.detail_counts), so the device
    page's payload is one query plus its prefetches, not two dozen COUNTs."""
    from profiles.models import DeviceProfileAssignment

    qs = (
        # select_related every FK the serializer dereferences per row - role,
        # rack, status, platform, location, cluster were method-field lookups
        # doing one query each, so the list ran ~430 extra queries (see the
        # DeviceSerializer getters). Pulling them into the join keeps the list
        # to a handful of queries.
        Device.objects.select_related(
            "device_type", "device_type__platform", "device_type__manufacturer",
            "site", "site__region", "primary_ip",
            "role", "rack", "status", "platform", "location", "cluster",
            # The platform's end-of-life mapping (#8), for the EoL column.
            "platform__eol_mapping",
        )
        # The secondary and OOB addresses, the DIN cabinet and rail and the
        # config template (resolved device -> role -> platform) are
        # prefetched, not joined: with them the query had 17 LEFT JOINs and
        # Postgres took ~120 ms to plan what runs in 8 ms (#254, #288). A
        # relation no row on the page uses costs no query. The templates come
        # without their bodies - a page is up to 10,000 rows and the row only
        # shows the name.
        .prefetch_related(
            TAGS, "secondary_ip", "oob_ip", "cabinet", "din_rail", "room", "station",
            # Device profiles, in order, for the Profiles column and card -
            # a plain list on a list page (#483), a manager on one device
            # (its write responses must read it fresh).
            (
                "device_profile_assignments__profile" if one
                else listed.prefetch(
                    "device_profile_assignments",
                    DeviceProfileAssignment.objects.select_related("profile"),
                )
            ),
            *(
                Prefetch(
                    f"{path}config_template",
                    queryset=ExportTemplate.objects.defer("template_code", "description"),
                )
                for path in ("", "role__", "platform__")
            ),
        )
        # interface_count is shown/served on the list, as a
        # correlated subquery. The joined COUNT(DISTINCT) it and ip_count replaced
        # multiplied every device's addresses by its interfaces before
        # grouping - a 48-port switch with ten addresses was 480 rows - and a
        # page of a hundred devices took a quarter of a second in that join.
        .annotate(
            interface_count_annotated=_count_of(Interface, "device"),
            # Support coverage (#421): the latest covered day and how many
            # contracts cover the device - two more correlated subqueries.
            **support_coverage.device_annotations(),
            # Installed software's soonest end (#436), for Next end of life,
            # and how many installs there are, for the Software tab.
            **software_end_annotations("device"),
            install_count_annotated=_count_of(InstalledSoftware, "device"),
        )
    )
    if counts:
        # The backing VM (an intended router VM) rides the same row: a reverse
        # one-to-one join instead of a query of its own.
        qs = qs.select_related("virtual_chassis", "backing_vm").annotate(
            **detail_counts.device_annotations()
        )
    # One row: no ordering to compile or plan.
    return qs.order_by() if one else qs.all().order_by(NATURAL_NAME)


@extend_schema_view(
    list=extend_schema(parameters=[
        OpenApiParameter(
            name="cooling_method",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description=(
                "The device's effective cooling method - its own, else its "
                "type's, else air: air, liquid, hybrid or immersion."
            ),
        ),
        OpenApiParameter(
            name="cooling_mismatch",
            type=OpenApiTypes.BOOL,
            location=OpenApiParameter.QUERY,
            description=(
                "1: only devices whose rack's cooling capability does not take "
                "their effective method or an installed module's - a device "
                "in a bay with no rack of its own by its parent's rack; "
                "0: the rest."
            ),
        ),
        OpenApiParameter(
            name="bay_children",
            type=OpenApiTypes.BOOL,
            location=OpenApiParameter.QUERY,
            description=(
                "With rack: 1 also lists the devices in the rack's devices' "
                "bays that have no rack of their own."
            ),
        ),
        OpenApiParameter(
            name="cooling_unconnected",
            type=OpenApiTypes.BOOL,
            location=OpenApiParameter.QUERY,
            description=(
                "1: only liquid, hybrid or immersion devices with no cooling "
                "intake connected to a feed or an outflow."
            ),
        ),
        SOFTWARE_TARGET_PARAMETER,
        OpenApiParameter(
            name="effective_platform",
            type=OpenApiTypes.UUID,
            location=OpenApiParameter.QUERY,
            description="Devices with this platform, or with none and a device type that has it.",
        ),
        *SOFTWARE_VERSION_PARAMETERS,
    ]),
)
class DeviceViewSet(
    TableListMixin, PrtgCleanupDeleteMixin, FieldWriteAllowList, CloneableMixin,
    ImageAttachmentMixin, DeviceDependencyActionsMixin, AddressActionsMixin,
    TenantScopedViewSet,
):
    # Reads of the collection beside the list (auth_api.working_site).
    working_site_actions = ("coverage_summary", "port_utilization_rollup")
    queryset = _device_rows()
    detail_queryset = _device_rows(one=True, counts=True)
    one_queryset = _device_rows(one=True)
    # ``?picker=palette`` (the topology diagram builder) lists every device at
    # once, so it starts from its own base: only the columns and joins its rows
    # print, none of the list's per-row count subqueries or tag prefetch.
    # Grouped by role, then natural name; role-less devices last.
    palette_queryset = (
        Device.objects.select_related(
            "role", "device_type", "device_type__manufacturer",
            "site", "location", "rack", "status",
        )
        .only(
            "id", "numid", "name",
            "role", "role__name", "role__slug", "role__color", "role__icon",
            "role__is_patch_panel",
            "device_type", "device_type__name", "device_type__model",
            "device_type__front_image", "device_type__manufacturer",
            "device_type__manufacturer__name",
            "site", "site__name", "location", "location__name",
            "rack", "rack__name",
            "status", "status__name", "status__slug", "status__color",
        )
        .order_by(
            natural("role__name").asc(nulls_last=True),
            NATURAL_NAME,
        )
    )
    serializer_class = DeviceSerializer
    pagination_class = StandardPagination
    # Server paging, sorting, facets and the slim row (#482, #487).
    table_spec = list_specs.DEVICE_TABLE

    def get_object(self):
        """The device, with what its module bays hold where its 3D model
        names bays (api.model_3d.installed_parts): the detail read's
        ``model_3d_effective`` lists them, scoped to the reader."""
        from . import model_3d

        obj = super().get_object()
        # One device: its template names are only read by a drawn model.
        model_3d.installed_parts(
            [obj], self.request.user, _get_active_tenant(self.request),
            names=model_3d.effective_owner(obj) is not None,
        )
        return obj
    rbac_action_map = {
        **PrtgCleanupDeleteMixin.rbac_action_map, **object_report.RBAC_ACTIONS,
        "bulk_create": "add",
    }
    # Field-level write allow-list, read by api.editable_fields - devices have
    # NO bulk-update endpoint, so this only powers planned changes and any
    # future single-field write path. Rack *placement* scalars (position, face,
    # rack_side, mount) are deliberately absent: they interact, so they need a
    # multi-field write, and the serializer rejects an inconsistent one.
    editable_str_fields = (
        "description", "comments", "serial_number", "asset_tag", "airflow",
        "cooling_method",
        "software_version", "order_ref",
    )
    editable_date_fields = ("expected_on",)
    editable_fk_fields = {
        "status_id": Status, "role_id": DeviceRole, "platform_id": Platform,
        "site_id": Site, "location_id": Location, "room_id": Room, "rack_id": Rack,
    }
    # Name/serial/asset-tag/IPs are identity; rack placement is left blank so the
    # clone doesn't fight for the source's rack unit. Carry type/role/site/etc.
    clone_fields = (
        "device_type", "role", "platform", "status", "site", "location", "room",
        "cluster", "airflow", "cooling_method", "description", "comments",
        "topology_card", "topology_photo_size", "topology_port_name",
        "width_mm", "height_mm", "depth_mm",
    )

    @action(detail=True, methods=["get"], url_path="spec-sheet")
    def spec_sheet(self, request, pk=None):
        """A printable PDF datasheet of this object (#150): header, stat boxes,
        details, components, interfaces, comments and images. Inline by
        default; ``?download=1`` forces a download."""
        from django.http import HttpResponse

        from .spec_sheets import render_spec_pdf, spec_filename

        obj = self.get_object()
        # ``?variant=hardware`` puts the parts first: CPU, memory and storage
        # totals as the stat boxes, one table per kind, no interfaces.
        # ``?variant=full`` is the datasheet with the hardware block added.
        variant = request.query_params.get("variant", "")
        kind = {"hardware": "device_hardware", "full": "device_full"}.get(variant, "device")
        pdf = render_spec_pdf(kind, obj, request)
        disposition = "attachment" if request.query_params.get("download") else "inline"
        resp = HttpResponse(pdf, content_type="application/pdf")
        suffix = f"-{variant}" if kind != "device" else ""
        resp["Content-Disposition"] = (
            f'{disposition}; filename="{spec_filename(obj, suffix)}"'
        )
        return resp

    @object_report.describe_schema(object_report.DEVICE)
    @object_report.report_schema(object_report.DEVICE)
    @action(detail=False, methods=["get", "post"], url_path="report")
    def report(self, request):
        """A PDF report of these objects (api.object_report); GET says what
        one can hold."""
        return object_report.export(request, object_report.DEVICE)

    @object_report.file_schema(object_report.DEVICE)
    @action(detail=False, methods=["get"], url_name="report-file",
            url_path=r"report/file/(?P<token>[A-Za-z0-9_-]+)")
    def report_file(self, request, token=None):
        return object_report.export_file(request, object_report.DEVICE, token)

    @object_report.job_schema(object_report.DEVICE)
    @action(detail=False, methods=["get"], url_name="report-job",
            url_path=r"report/job/(?P<token>[A-Za-z0-9_-]+)")
    def report_job(self, request, token=None):
        return object_report.job_status(request, object_report.DEVICE, token)

    @object_report.job_file_schema(object_report.DEVICE)
    @action(detail=False, methods=["get"], url_name="report-job-file",
            url_path=r"report/job/(?P<token>[A-Za-z0-9_-]+)/file")
    def report_job_file(self, request, token=None):
        return object_report.job_file(request, object_report.DEVICE, token)

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="cooling-path")
    def cooling_path(self, request, pk=None):
        """Where the device's coolant comes from (#434): each cooling
        intake's path upstream - through CDUs - to its feed and source,
        loop-guarded and at most eight devices deep; hops the caller may not
        view come back hidden (api.cooling_trace)."""
        from .cooling_trace import device_path

        return Response(device_path(self.get_object(), request.user, _get_active_tenant(request)))

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="ups")
    def ups(self, request, pk=None):
        """What a UPS or a battery cabinet can do as it is fitted now: its
        rating, load, battery strings and runtime (api.ups). ``{"ups": null}``
        for any other device."""
        from .ups import summary

        return Response({"ups": summary(
            self.get_object(), request.user, _get_active_tenant(request))})

    @extend_schema(
        request={"multipart/form-data": {"type": "object", "properties": {
            "file": {"type": "string", "format": "binary"},
            "fit": {"type": "string"}, "up": {"type": "string"},
            "front": {"type": "string"},
        }}},
        responses={200: OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get", "post", "delete"], url_path="model",
            parser_classes=[MultiPartParser, FormParser])
    def model_file(self, request, pk=None):
        """The device's 3D model (api.model_3d). GET downloads what the 3D
        room draws for it - its own model, else its type's; POST a multipart
        ``file`` to set its own (overriding the type's), with optional
        ``fit`` / ``up`` / ``front``; DELETE removes its own, so it inherits
        again. Reading needs view on the device, writing change."""
        from . import model_3d

        device = self.get_object()
        out = model_3d.handle(request, device, slugify(device.name) or "model")
        return model_3d.respond(
            out, DeviceSerializer(device, context=self.get_serializer_context()).data
        )

    @extend_schema(
        request={"multipart/form-data": {"type": "object", "properties": {
            "file": {"type": "string", "format": "binary"},
        }}},
        responses={200: OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get", "post", "delete"], url_path="model-far",
            parser_classes=[MultiPartParser, FormParser])
    def model_far_file(self, request, pk=None):
        """The far-distance copy of the device's 3D model: GET serves the
        drawn model's (its own, else its type's), POST / DELETE set or remove
        its own, beside its own full model."""
        from . import model_3d

        device = self.get_object()
        out = model_3d.handle(request, device, slugify(device.name) or "model", far=True)
        return model_3d.respond(
            out, DeviceSerializer(device, context=self.get_serializer_context()).data
        )

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="model-generated")
    def model_generated(self, request, pk=None):
        """The generated 3D model the device draws (#544,
        api.model_generated), for a reader who may view the device but not
        its type; ``module=<id>`` with ``slot=w,h,d`` an installed module's,
        generated for its bay. 404 when it draws a model of its own."""
        from django.http import Http404

        from . import model_3d, model_generated

        # get_object loaded its parts, scoped to the reader.
        device = self.get_object()
        module_id = request.query_params.get("module")
        if not module_id:
            owner = model_generated.generated_owner(device)
            if owner is None:
                raise Http404("No generated model.")
            return model_generated.respond(request, owner.type, built=owner.built,
                                           device=device)
        row = next((r for r in model_3d.parts_of(device)
                    if r["module"] is not None and str(r["module"].pk) == str(module_id)), None)
        mt = row["type"] if row else None
        if mt is None or mt.model_3d:
            raise Http404("No generated model.")
        slot = model_generated.parse_slot(request.query_params.get("slot"))
        return model_generated.respond(request, mt, slot, device=device)

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"],
            url_path=r"port-part/(?P<part_id>[0-9a-fA-F-]{36})")
    def port_part(self, request, pk=None, part_id=None):
        """A port part's 3D model (api.port_parts) for a reader who may view
        the device but not device types: its generated model places it. The
        part must be the device's tenant's."""
        from django.http import Http404

        from . import model_3d, port_parts
        from .models import PortPart

        device = self.get_object()
        part = PortPart.objects.filter(tenant_id=device.tenant_id, pk=part_id).first()
        if part is None or not part.model_3d:
            raise Http404("No 3D model.")
        return model_3d.serve(part.model_3d, port_parts.filename_of(part))

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"],
            url_path=r"module-model/(?P<module_id>[0-9a-fA-F-]{36})")
    def module_model(self, request, pk=None, module_id=None):
        """The 3D model of the module installed as ``module_id`` (its module
        type's), for a reader who may view the device and that module. The
        3D room uses it when the reader may not view the module type."""
        from . import model_3d

        # get_object loaded its parts, scoped to the reader.
        device = self.get_object()
        return model_3d.serve_module(device, module_id)

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"],
            url_path=r"module-model-far/(?P<module_id>[0-9a-fA-F-]{36})")
    def module_model_far(self, request, pk=None, module_id=None):
        """The far-distance copy of an installed module's 3D model."""
        from . import model_3d

        # get_object loaded its parts, scoped to the reader.
        device = self.get_object()
        return model_3d.serve_module(device, module_id, far=True)

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"],
            url_path=r"accessory-model/(?P<accessory_id>[0-9a-fA-F-]{36})")
    def accessory_model(self, request, pk=None, accessory_id=None):
        """The 3D model of an accessory type (a plug seated in a cabled
        port, api.port_plugs) for a reader who may view the device but not
        module types. The part must be the device's tenant's."""
        from django.http import Http404

        from . import model_3d
        from .models import AccessoryType

        device = self.get_object()
        acc = AccessoryType.objects.filter(tenant_id=device.tenant_id, pk=accessory_id).first()
        if acc is None or not acc.model_3d:
            raise Http404("No 3D model.")
        return model_3d.serve(acc.model_3d, f"{slugify(acc.name) or 'accessory'}.glb")

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="studio")
    def studio(self, request, pk=None):
        """What the browser needs to render this device's own faces - its
        installed modules - and project its ports (api.model_studio). Nothing
        is stored here: the port map it makes is saved as the device's photo
        port override."""
        from . import model_3d, model_studio

        device = self.get_object()
        tenant = self._tenant_or_403()
        # The reader's bays and modules only, as the room loads them.
        model_3d.installed_parts([device], request.user, tenant)
        return Response(model_studio.device_payload(device, request.user, tenant))

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get", "put"], url_path="model-ports")
    def model_ports(self, request, pk=None):
        """The ports mapped onto the device's 3D model (api.model_ports): its
        own override, and what it draws - its own, else its type's while it
        draws the type's model. PUT ``{version, model_ports}`` saves the
        override (null inherits again); a stale version answers 409."""
        from . import model_ports

        return model_ports.handle(request, self.get_object())

    @extend_schema(
        summary="The device's locate beacon",
        request=inline_serializer(name="DeviceLocateRequest", fields={
            "on": serializers.BooleanField(),
            "minutes": serializers.IntegerField(required=False, min_value=1,
                                                    max_value=480),
        }),
        responses={200: OpenApiTypes.OBJECT},
    )
    @action(detail=True, methods=["get", "post"], url_path="locate")
    def locate(self, request, pk=None):
        """The locate beacon (api.led_state): ``{locate: {until, at, by} |
        null}``. POST ``{on: true}`` lights it for 30 minutes (``minutes``,
        1-480; on again renews it), ``{on: false}`` puts it out. Lighting it
        needs change on the device; each switch is in its change log."""
        from django.utils import timezone

        from auth_api import rbac

        from .led_state import LOCATE_MINUTES, locate_state, set_locate
        from .views import _get_active_tenant

        device = self.get_object()
        if request.method == "GET":
            return Response({"locate": locate_state(device, timezone.now())})
        tenant = _get_active_tenant(request)
        if not rbac.can_act_on(request.user, tenant, "device", "change", device):
            raise PermissionDenied("Locating a device needs change on it.")
        data = request.data if isinstance(request.data, dict) else {}
        on = data.get("on")
        if not isinstance(on, bool):
            raise ValidationError({"on": "true or false."})
        minutes = data.get("minutes", LOCATE_MINUTES)
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not (
                1 <= minutes <= 480):
            raise ValidationError({"minutes": "A whole number of minutes, 1-480."})
        return Response({"locate": set_locate(device, on, request.user, minutes=minutes)})

    @action(detail=True, methods=["get"], url_path="config-context")
    def config_context(self, request, pk=None):
        from .config_context import render_config_context

        return Response(render_config_context(self.get_object()))

    @extend_schema(
        summary="The device's support & warranty coverage",
        responses={200: support_coverage.schema("device")},
    )
    @action(detail=True, methods=["get"], url_path="coverage")
    def coverage(self, request, pk=None):
        """Status, the contracts covering the device (best first) and the
        lifecycle flags (#421)."""
        from .support_coverage_api import device_coverage

        return Response(device_coverage(request, self.get_object()))

    @extend_schema(
        summary="Devices per support coverage status",
        parameters=[
            OpenApiParameter("site", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("manufacturer", OpenApiTypes.UUID, OpenApiParameter.QUERY),
        ],
        responses={200: support_coverage.schema("summary")},
    )
    @action(detail=False, methods=["get"], url_path="coverage-summary")
    def coverage_summary(self, request):
        """The Support coverage dashboard widget (#421): counts per status
        over the devices the caller can see - narrowed like the list - and
        the contracts that end soonest."""
        from .support_coverage_api import coverage_summary

        return Response(coverage_summary(request, self.get_queryset()))

    @action(detail=True, methods=["get"], url_path="port-utilization")
    def port_utilization(self, request, pk=None):
        """Connected / reserved / free counts per port kind (issue #64) - see
        ``port_utilization`` for the rules."""
        from core.effective_settings import port_count_virtual

        from .port_utilization import utilization_payload

        device = self.get_object()
        return Response(utilization_payload(
            Device.objects.filter(pk=device.pk),
            count_virtual=port_count_virtual(_get_active_tenant(request)),
        ))

    @action(detail=True, methods=["get"], url_path="stack-links")
    def stack_links(self, request, pk=None):
        """The device's stack ports in a ring derived from member order, by
        port id, with the far end (``api.stack_cables.derived_for_device``)
        - for the port pages and tabs, where no cable is recorded."""
        from .stack_cables import derived_for_device

        device = self.get_object()
        return Response({"ports": derived_for_device(
            device, request.user, _get_active_tenant(request))})

    @action(detail=False, methods=["get"], url_path="port-utilization")
    def port_utilization_rollup(self, request):
        """Every device with counted ports + its fill level, for the capacity
        roll-up view (issue #64). Twelve GROUP BY aggregates total - never
        per-device queries - and it rides the list queryset, so ?site= /
        ?device_type= / ?role= narrow it like any device list. A device whose
        ports are all uncounted (virtual, rear) has no fill level to show.

        ``?ids=<uuid>,<uuid>,…`` (at most ``PORT_UTIL_MAX_IDS``) narrows it to
        those devices - the Devices list asks for the page on screen (#488).
        The ids only narrow the tenant's own devices.
        """
        import uuid as _uuid

        from core.effective_settings import port_count_virtual

        from .port_utilization import device_port_counts, used_pct

        count_virtual = port_count_virtual(_get_active_tenant(request))
        devices = self.get_queryset()
        raw = request.query_params.get("ids")
        if raw is not None:
            parts = [p for p in raw.split(",") if p.strip()]
            if len(parts) > PORT_UTIL_MAX_IDS:
                return Response(
                    {"ids": [f"At most {PORT_UTIL_MAX_IDS} ids per request."]}, status=400
                )
            try:
                ids = [_uuid.UUID(p.strip()) for p in parts]
            except ValueError:
                return Response({"ids": ["Expected comma-separated device ids."]}, status=400)
            # Resolve the visible ids once against the scoped list queryset,
            # then count from a plain one: the list's annotations otherwise
            # ride along as a subquery in each of the twelve aggregates.
            allowed = list(devices.filter(id__in=ids).values_list("id", flat=True))
            devices = Device.objects.filter(id__in=allowed)
        counts = {
            device_id: row
            for device_id, row in device_port_counts(
                devices, count_virtual=count_virtual
            ).items()
            if row["total"]
        }
        # Only what the rows print - whole Device rows (custom fields, photo
        # markers, every joined catalog) for a hall of devices cost half a
        # second of transfer and decoding on their own.
        meta = devices.filter(id__in=counts).values(
            "id", "name", "site_id", "site__name", "rack_id", "rack__name",
            "role_id", "role__name", "role__color", "device_type__name",
        )
        rows = []
        for d in meta:
            row = counts[d["id"]]
            rows.append({
                "id": str(d["id"]),
                "name": d["name"],
                "site": {"id": str(d["site_id"]), "name": d["site__name"]}
                if d["site_id"] else None,
                "rack": {"id": str(d["rack_id"]), "name": d["rack__name"]}
                if d["rack_id"] else None,
                "role": {"name": d["role__name"], "color": d["role__color"]}
                if d["role_id"] else None,
                "device_type": d["device_type__name"],
                "total": row["total"],
                "connected": row["connected"],
                "reserved": row["reserved"],
                "free": row["free"],
                "marked": row["marked"],
                "pct": used_pct(row),
            })
        rows.sort(key=lambda r: (-r["pct"], r["name"]))
        return Response({"results": rows, "count_virtual": count_virtual})

    # Marker kind → (component relation, CableTermination kind); kept as an
    # alias of the shared table in ``face_ports``.
    _FACE_PORT_KINDS = FACE_PORT_KINDS

    # Observed-vs-intent difference → the one-line label a marker wears. Keeps
    # the phrasing in one place so 2D hovercards and the 3D HUD agree.
    @staticmethod
    def _face_drift_label(item: dict) -> str:
        kind = item.get("kind")
        if kind == "part_status":
            return f"SNMP says {item.get('observed')}"
        if kind == "interface_mismatch":
            return f"{item.get('field')}: SNMP says {item.get('observed')}"
        if kind == "ip_missing":
            return f"SNMP reports {item.get('ip')}, not recorded"
        if kind == "interface_stale":
            return "not reported by SNMP"
        return "differs from SNMP"

    def _face_drift(self, device) -> dict[str, str]:
        """Drift labels for this device's components, keyed by component id.

        Imported inside the method: ``monitoring`` imports ``api``, so a
        module-level import would close the cycle.
        """
        from monitoring.snmp_drift import compute_device_drift

        out: dict[str, str] = {}
        for item in compute_device_drift(device, device.tenant):
            cid = item.get("part_id") or item.get("interface_id")
            # First difference wins - the marker only has room for one line, and
            # its job is "look here", not "here is the full report".
            if cid and cid not in out:
                out[cid] = self._face_drift_label(item)
        return out

    @action(detail=True, methods=["get"], url_path="face-ports")
    def face_ports(self, request, pk=None):
        """Resolve this device's photo-port markers (from its device type's
        ``image_ports``) to the device's REAL components: the port id, its
        cable-termination kind, whether it's already cabled, and whether SNMP
        sees it differently than the record does. The 3D room view needs this to
        turn a clicked marker into a termination it can cable - the marker
        itself only carries a template name - and to flag drift without a
        second request per device in the rack.

        Power ports/outlets no marker covers are appended to ``rear`` as
        synthetic entries (marker == the component's own name): the room draws
        deterministic quads for them, and those must resolve here like any
        photo port or they could never start a connection."""
        device = self.get_object()
        return Response(self._face_ports_payload(device))

    @extend_schema(parameters=[
        OpenApiParameter(
            name="ids", type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
            description="Comma-separated device ids, up to 200.",
        ),
        OpenApiParameter(
            name="drift", type=OpenApiTypes.BOOL, location=OpenApiParameter.QUERY,
            description="Add each marker's SNMP drift - costs queries per device.",
        ),
    ])
    @action(detail=False, methods=["get"], url_path="face-ports")
    def face_ports_bulk(self, request):
        """``?ids=a,b,c`` → ``{device id: {front, rear}}`` for up to 200 devices
        the caller may view. The 3D room resolves a rack's worth of markers
        in one request instead of one per device - forty round trips for a
        full cabinet was what made its photo ports take seconds to light up.

        Resolved together (``api.port_state.FacePortLoader``), so the request
        costs the same number of queries for two devices or two hundred. SNMP
        drift costs queries per device, so entries carry ``drift: null``
        unless ``drift=1`` asks for it."""
        import uuid

        ids = []
        for raw in (request.query_params.get("ids") or "").split(","):
            raw = raw.strip()
            if not raw:
                continue
            try:
                ids.append(uuid.UUID(raw))
            except ValueError:
                continue
        ids = ids[:200]
        if not ids:
            return Response({})
        devices = self.get_queryset().filter(pk__in=ids).select_related("device_type")
        tenant = _get_active_tenant(request)
        loader = FacePortLoader(devices, user=request.user, tenant=tenant)
        peers = PeerScope(request.user, tenant, loader.far_components())
        with_drift = (request.query_params.get("drift") or "").lower() in ("1", "true", "yes")
        out = {}
        for device in loader.devices:
            payload = loader.payload(device, peer=peers.far_end)
            if with_drift:
                self._add_face_drift(device, payload)
            out[str(device.id)] = payload
        return Response(out)

    def _face_ports_payload(self, device) -> dict:
        """The resolved markers of one device, with drift - see
        ``face_ports``."""
        tenant = _get_active_tenant(self.request)
        loader = FacePortLoader([device], user=self.request.user, tenant=tenant)
        peers = PeerScope(self.request.user, tenant, loader.far_components())
        payload = loader.payload(device, peer=peers.far_end)
        self._add_face_drift(device, payload)
        return payload

    def _add_face_drift(self, device, payload) -> None:
        """Fill each resolved entry's ``drift`` from SNMP. The fields beside
        it stay the SOURCE OF TRUTH - drift is drawn beside intent, never
        over it."""
        drift = self._face_drift(device)
        if not drift:
            return
        for entry in payload["front"] + payload["rear"]:
            if entry["id"]:
                entry["drift"] = drift.get(entry["id"])

    def _render_target(self, request, device):
        """What ``?template=`` / ``?bundle=`` name for this device: a
        ``(template, bundle)`` pair with exactly one set, or an error text."""
        from .config_bundles import BundleLookupError, resolve_bundle
        from .models import ExportTemplate, resolve_config_template
        from .views import _get_active_tenant

        tenant = _get_active_tenant(request)
        bundle_param = request.query_params.get("bundle")
        if bundle_param:
            try:
                return None, resolve_bundle(tenant, device, bundle_param), ""
            except BundleLookupError as exc:
                return None, None, str(exc)
        tid = request.query_params.get("template")
        tmpl = ExportTemplate.objects.filter(
            id=tid, tenant=tenant
        ).first() if (tid and tenant) else None
        if tmpl is None and not tid:
            tmpl = resolve_config_template(device)
        if tmpl is None:
            return None, None, "Unknown template."
        return tmpl, None, ""

    @action(detail=True, methods=["get"])
    def render(self, request, pk=None):
        """Render this device's intended config.

        ``?template=<export-template-id>`` renders one file (the device's
        bound config template when omitted) and answers ``{output, template,
        path, sha256, pushed, drift, diff}``. ``?bundle=<id|name|role>``
        renders every file of a bundle as ``{bundle, files: {path: {...}}}``;
        add ``&archive=tar`` for a tarball. ``pushed``/``drift``/``diff`` say
        how the render compares with what a push tool last recorded. A
        directory template (target path ending in ``/``) answers like a
        bundle: ``{template, template_id, path, files: {path: {...}}}``.
        """
        from django.http import HttpResponse
        from jinja2 import TemplateError

        from .config_bundles import (
            attach_push_state,
            render_bundle,
            render_template_files,
            tar_of,
        )

        device = self.get_object()
        tmpl, bundle, error = self._render_target(request, device)
        if error:
            return Response({"detail": error}, status=drf_status.HTTP_400_BAD_REQUEST)
        try:
            if bundle is not None:
                files = render_bundle(bundle, device, request.user)
            else:
                files = render_template_files(tmpl, device, request.user)
            attach_push_state(device, files)
            if request.query_params.get("archive") == "tar":
                archive = tar_of(files, device.name)
        except (TemplateError, ValueError) as exc:
            return Response({"detail": str(exc)}, status=drf_status.HTTP_400_BAD_REQUEST)
        if request.query_params.get("archive") == "tar":
            resp = HttpResponse(archive, content_type="application/x-tar")
            resp["Content-Disposition"] = f'attachment; filename="{device.name}.tar"'
            return resp
        if bundle is not None:
            return Response({"bundle": bundle.name, "files": files})
        if tmpl.is_directory:
            return Response({
                "template": tmpl.name, "template_id": str(tmpl.id),
                "path": tmpl.target_path, "files": files,
            })
        return Response(next(iter(files.values())))

    @action(detail=False, methods=["get"], url_path="render")
    def render_many(self, request):
        """Render one template or bundle for many devices in one call.

        ``?template=<id>`` or ``?bundle=<id|name|role>``, narrowed by the
        device list's own filters (``?role=<id>``, ``?site=``, ``?platform=``,
        ``?search=``) plus ``?role_slug=leaf`` for a tool that knows roles
        by name. Answers ``{devices: {id: {name, files: {path: {sha256,
        drift, output}}}}, skipped: {id: reason}}``. ``&hashes=1`` leaves the
        text out, for a tool that only wants to know what changed. Capped at
        500 devices.
        """
        from jinja2 import TemplateError

        from .config_bundles import (
            MAX_BULK_DEVICES,
            attach_push_state,
            render_bundle,
            render_template_files,
        )

        qs = self.get_queryset().select_related("role", "platform", "site")
        p = request.query_params
        if p.get("role_slug"):
            qs = qs.filter(role__slug=p["role_slug"])
        qs = qs.order_by("name")
        total = qs.count()
        if total > MAX_BULK_DEVICES:
            return Response(
                {"detail": f"{total} devices match; the cap is {MAX_BULK_DEVICES}. "
                           f"Narrow it with role, site, platform or search."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        hashes_only = p.get("hashes") in ("1", "true")
        out: dict = {}
        skipped: dict = {}
        for device in qs:
            tmpl, bundle, error = self._render_target(request, device)
            if error:
                skipped[str(device.id)] = error
                continue
            try:
                if bundle is not None:
                    files = render_bundle(bundle, device, request.user)
                else:
                    files = render_template_files(tmpl, device, request.user)
            except (TemplateError, ValueError) as exc:
                skipped[str(device.id)] = str(exc)
                continue
            attach_push_state(device, files)
            if hashes_only:
                for row in files.values():
                    row.pop("output", None)
                    row.pop("diff", None)
            out[str(device.id)] = {"name": device.name, "files": files}
        return Response({"devices": out, "skipped": skipped})

    @action(detail=True, methods=["post"], url_path="config-pushed")
    def config_pushed(self, request, pk=None):
        """A push tool records what it just put on this device.

        Body: ``{"files": [{"path", "sha256", "output"?, "template"?}],
        "bundle"?: name, "source"?: "ansible", "note"?: "..."}`` - or the
        single-file shorthand ``{"path", "sha256", "output"?}``. ``output``
        is kept for a later diff when it is under 1 MB; the hash always is.
        """
        import hashlib

        from django.utils import timezone

        from integrations.models import ConfigPush

        from .config_bundles import MAX_PUSH_OUTPUT
        from .models import ExportTemplate
        from .views import _get_active_tenant

        device = self.get_object()
        tenant = _get_active_tenant(request)
        data = request.data or {}
        rows = data.get("files")
        if rows is None:
            rows = [data]
        if not isinstance(rows, list) or not rows:
            return Response({"files": "A list of files."}, status=drf_status.HTTP_400_BAD_REQUEST)
        if len(rows) > 50:
            return Response({"files": "At most 50 files per push."},
                            status=drf_status.HTTP_400_BAD_REQUEST)
        now = timezone.now()
        made = []
        for i, row in enumerate(rows):
            if not isinstance(row, dict):
                return Response({"files": f"Entry {i} is not an object."},
                                status=drf_status.HTTP_400_BAD_REQUEST)
            path = str(row.get("path") or "").strip()
            output = row.get("output")
            output = output if isinstance(output, str) else ""
            digest = str(row.get("sha256") or "").strip().lower()
            if not digest and output:
                digest = hashlib.sha256(output.encode()).hexdigest()
            if not path or len(digest) != 64:
                return Response(
                    {"files": f"Entry {i} needs a path and a sha256 (or the output)."},
                    status=drf_status.HTTP_400_BAD_REQUEST,
                )
            if output and hashlib.sha256(output.encode()).hexdigest() != digest:
                return Response(
                    {"files": f"Entry {i}: the sha256 does not match the output."},
                    status=drf_status.HTTP_400_BAD_REQUEST,
                )
            tmpl = None
            if row.get("template") and tenant is not None:
                tmpl = ExportTemplate.objects.filter(
                    id=row["template"], tenant=tenant
                ).first()
            made.append(ConfigPush(
                tenant=device.tenant, device=device, path=path[:255],
                template=tmpl, bundle=str(data.get("bundle") or "")[:128],
                sha256=digest,
                output=output if len(output) <= MAX_PUSH_OUTPUT else "",
                pushed_by=request.user if request.user.is_authenticated else None,
                source=str(data.get("source") or "")[:64],
                note=str(data.get("note") or "")[:255],
                pushed_at=now,
            ))
        ConfigPush.objects.bulk_create(made)
        return Response(
            {"recorded": [{"path": m.path, "sha256": m.sha256} for m in made],
             "pushed_at": now.isoformat()},
            status=drf_status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"])
    def inventory(self, request, pk=None):
        """What Ansible sees for this one device - its groups + hostvars, the
        same data the /api/inventory/ansible/ export carries for this host."""
        from .inventory_views import (
            device_groups, device_hostvars, with_inventory_relations,
        )

        # get_object() enforces tenant + RBAC; re-load that same row with the
        # inventory relations so the helpers below stay query-light.
        obj = self.get_object()
        d = with_inventory_relations(
            Device.objects.filter(pk=obj.pk)
        ).first() or obj
        return Response({
            "host": d.name,
            "ansible_host": d.primary_ip.ip_address if d.primary_ip_id else None,
            "groups": sorted(device_groups(d)),
            "hostvars": device_hostvars(d),
        })

    @action(detail=True, methods=["post"])
    def deploy(self, request, pk=None):
        """Dispatch a deploy for this device to an AutomationTarget, or run a
        deploy pipeline for it. Body: {"target_id": "<id>"} or
        {"pipeline_id": "<id>"}, plus an optional "dry_run": true.
        """
        from integrations.dispatch import enqueue_deploy
        from integrations.models import AutomationTarget
        from .views import _get_active_tenant

        tenant = _get_active_tenant(request)
        body = request.data or {}
        dry_run = bool(body.get("dry_run"))
        if body.get("pipeline_id"):
            from integrations.pipelines_api import (
                DeployPipelineRunSerializer,
                resolve_pipeline,
                start_for,
            )

            device = self.get_object()
            if tenant is None:
                return Response({"detail": "No active tenant selected."},
                                status=drf_status.HTTP_400_BAD_REQUEST)
            pipeline, err = resolve_pipeline(request, tenant, body["pipeline_id"], "device")
            if err:
                return err
            prun, err = start_for(request, pipeline, [device.id], dry_run=dry_run)
            if err:
                return err
            return Response(
                {"kind": "pipeline",
                 **DeployPipelineRunSerializer(prun, context={"request": request}).data},
                status=202,
            )
        tid = body.get("target_id")
        target = AutomationTarget.objects.filter(
            id=tid, tenant=tenant, enabled=True
        ).first() if (tid and tenant) else None
        if target is None:
            return Response({"detail": "Unknown or disabled target."},
                            status=drf_status.HTTP_400_BAD_REQUEST)
        device = self.get_object()
        run = enqueue_deploy(target, [device.id], event="manual", user=request.user,
                             dry_run=dry_run)
        from integrations.api import DeployRunSerializer
        return Response({"kind": "target", **DeployRunSerializer(run).data}, status=202)

    @action(detail=True, methods=["get", "post"], url_path="config-state")
    def config_state(self, request, pk=None):
        """Read or report this device's intended-vs-actual config drift (P3).

        GET  → the latest stored state (404 if never reported).
        POST → the runner reports actual config. Body:
               {"actual_config": "...", "intended_config"?: "...",
                "template"?: "<export-template-id>", "source"?: "ansible"}.
               If `intended_config` is omitted but `template` is given, Danbyte
               renders it; otherwise drift is `unknown`. Danbyte diffs and stores.
        """
        from django.utils import timezone

        from core.text_id import text_id
        from integrations.api import DeviceConfigStateSerializer
        from integrations.drift import compute_drift
        from integrations.models import DeviceConfigState
        from .views import _get_active_tenant

        device = self.get_object()

        def shown(state) -> dict:
            """The config text (a runner's report or a stored config) can hold
            secrets: it takes view_config, as stored configs and Oxidized
            backups do. The drift status stays readable with device view."""
            from auth_api import rbac

            data = DeviceConfigStateSerializer(state).data
            if not rbac.can_act_on(request.user, _get_active_tenant(request), "device",
                                   "view_config", device):
                data.update(intended_config="", actual_config="", diff="",
                            config_hidden=True)
            else:
                data["text_id"] = text_id(state.tenant_id, state.actual_config)
            return data

        if request.method == "GET":
            state = DeviceConfigState.objects.filter(device=device).first()
            if state is None:
                return Response({"detail": "No config state reported yet."},
                                status=drf_status.HTTP_404_NOT_FOUND)
            return Response(shown(state))

        tenant = _get_active_tenant(request)
        data = request.data or {}
        actual = data.get("actual_config") or ""
        intended = data.get("intended_config") or ""
        tmpl = None
        tid = data.get("template")
        if tid:
            from .models import ExportTemplate
            tmpl = ExportTemplate.objects.filter(id=tid, tenant=tenant).first()
        if tmpl is not None and tmpl.is_directory:
            # One running config per device; a directory of files has no
            # single text to compare. Its files compare per path through
            # config-pushed and the render's drift.
            return Response(
                {"template": f"{tmpl.name} renders a directory of files; report "
                             "them per file through config-pushed."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        # If no intended config was posted, render it from the named template.
        if not intended and tmpl is not None:
            from jinja2 import TemplateError
            from .export_templates import render_device_config
            try:
                intended = render_device_config(tmpl, device, tmpl.tenant, request.user)
            except (TemplateError, ValueError):
                intended = ""
        status_val, diff = compute_drift(intended, actual)
        state, _ = DeviceConfigState.objects.update_or_create(
            device=device,
            defaults={
                "tenant": device.tenant,
                "template": tmpl,
                "status": status_val,
                "intended_config": intended,
                "actual_config": actual,
                "diff": diff,
                "source": (data.get("source") or "")[:64],
                "reported_at": timezone.now(),
            },
        )
        return Response(shown(state), status=drf_status.HTTP_200_OK)

    def _palette(self) -> bool:
        """``?picker=palette`` on the list: the diagram builder's palette."""
        return (
            self.action == "list" and self.request is not None
            and self.request.query_params.get("picker") == "palette"
        )

    def _one(self) -> bool:
        """A route under one device (``/api/devices/<pk>/...``)."""
        return bool(getattr(self, "kwargs", {}).get(self.lookup_url_kwarg or self.lookup_field))

    def get_serializer_class(self):
        if self._palette():
            return DevicePaletteSerializer
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            if self.request.query_params.get("with_vc") == "1":
                return DeviceVcPickerSerializer
            return DevicePickerSerializer
        return DeviceSerializer

    def get_queryset(self):
        if self._palette():
            # Swap the base only - tenant scoping, RBAC rows and every list
            # filter below apply to the palette exactly as to the list.
            self.queryset = self.palette_queryset
        elif self.action == "retrieve":
            # The device page's read: its tab counts in the one query.
            self.queryset = self.detail_queryset
        elif self._one():
            self.queryset = self.one_queryset
        elif self.action in ("table_facets", "table_ids") or (
            self.is_table_view() and not self.table_uses_full_queryset()
        ):
            # The slim row and the rail: only what the table reads (#487).
            self.queryset = list_specs.device_table_rows()
        qs = super().get_queryset()
        if self.is_table_view():
            qs = self.table_include_needs(qs)
        if self.request:
            from .topology_views import _uuid_list_param, _uuid_param

            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = (qs.filter(name__icontains=s) | qs.filter(serial_number__icontains=s)
                      | qs.filter(asset_tag__icontains=s) | qs.filter(order_ref__icontains=s)
                      | qs.filter(description__icontains=s)) | qs.filter(cf_text_q(qs.model, s))
            # The with_vc picker reads each device's chassis - pull it in one join.
            if self.request.query_params.get("with_vc") == "1":
                qs = qs.select_related("virtual_chassis")
            # ?eol=<status> - the platform's end-of-life status (#8).
            from compliance.eol import apply_status_filter

            qs = apply_status_filter(qs, self.request, "platform__eol_mapping__")
            # ?coverage=<status> - support & warranty coverage (#421).
            qs = support_coverage.apply_device_filter(qs, self.request)
            # ?software_target=on|off|unknown (#395).
            qs = software_target.apply_filter(qs, self.request)
            # ?effective_platform= - its own platform, else its type's.
            effective = _uuid_param(self.request.query_params, "effective_platform")
            if effective:
                qs = qs.filter(software_target.runs_q(Device, effective))
            # ?software_version= / ?software_version_source= (#451).
            qs = software_versions.apply_list_filters(qs, self.request)
            # ?prtg=linked|unlinked|up|degraded|down|unknown - the PRTG roll-up.
            # On a delete ``prtg`` says what happens in PRTG instead.
            if self.action not in ("destroy", "bulk_delete"):
                from prtg.filters import apply_device_filter as prtg_filter

                qs = prtg_filter(qs, self.request)
            contract = _uuid_param(self.request.query_params, "support_contract")
            if contract:
                qs = qs.filter(support_coverage__contract_id=contract)
            for key, field in (("site", "site_id"), ("device_type", "device_type_id"),
                               ("status", "status"),
                               ("role", "role_id"), ("platform", "platform_id"),
                               ("location", "location_id"),
                               ("manufacturer", "device_type__manufacturer_id")):
                v = self.request.query_params.get(key)
                if v:
                    qs = qs.filter(**{field: v})
            # ?cluster=<id>: the cluster's hosts (the cluster page, #515) -
            # the devices whose cluster it is, plus the hosts its VMs run on.
            # A hypervisor sync links a VM to an existing host Device by node
            # name without touching that Device's cluster, so the FK alone
            # would miss hosts the operator modelled before the first sync.
            cluster = _uuid_param(self.request.query_params, "cluster")
            if cluster:
                qs = qs.filter(
                    Q(cluster_id=cluster)
                    | Q(id__in=VirtualMachine.objects.filter(
                        cluster_id=cluster, device__isnull=False,
                    ).values("device_id"))
                )
            # ?rack=<id>, or comma-separated ids: the elevations wall reads
            # every rack's devices in one request, not one per rack (#431).
            racks = _uuid_list_param(self.request.query_params, "rack", limit=1000)
            if racks:
                # ?bay_children=1 adds the devices in the racks' devices'
                # bays with no rack of their own - the blades a rack cools
                # (#469), as its cooling counts them.
                if self.request.query_params.get("bay_children") in ("1", "true"):
                    qs = qs.filter(
                        Q(rack_id__in=racks)
                        | Q(rack__isnull=True, parent_bay__device__rack_id__in=racks)
                    )
                else:
                    qs = qs.filter(rack_id__in=racks)
            for key, field in (("cabinet", "cabinet_id"), ("din_rail", "din_rail_id"),
                               ("room", "room_id"), ("station", "station_id")):
                v = _uuid_param(self.request.query_params, key)
                if v:
                    qs = qs.filter(**{field: v})
            # Devices whose type mounts on a DIN rail of this profile (#277).
            profile = self.request.query_params.get("din_profile")
            if profile:
                from .model_pack import DIN_PROFILES

                if profile not in DIN_PROFILES:
                    raise ValidationError({"din_profile": f"One of {', '.join(DIN_PROFILES)}."})
                qs = qs.filter(device_type__din_profiles__contains=[profile])
            qs = self._cooling_filters(qs)
            # The physical hosts behind a virtualization source. There is no
            # FK from Device to the source - the honest link is that the source
            # syncs VMs onto them, or into a cluster they belong to. Covers a
            # host with no VMs yet, which a VM-only join would miss.
            virt_source = self.request.query_params.get("virt_source")
            if virt_source:
                qs = qs.filter(
                    Q(virt_guests__source_id=virt_source)
                    | Q(virtual_machines__virt_guests__source_id=virt_source)
                    | Q(
                        cluster__virtual_machines__virt_guests__source_id=(
                            virt_source
                        )
                    )
                ).distinct()
            # Region is an adjacency-list tree (no MPTT), so filtering by a
            # region must include devices in its descendant regions' sites.
            region = self.request.query_params.get("region")
            if region:
                qs = qs.filter(site__region_id__in=_region_and_descendant_ids(region))
            # ?tag=<slug> (repeatable) - AND semantics, matching the HTML list
            # pages' tag rail (see api/filters.apply_tag_filter).
            tag_slugs = [t for t in self.request.query_params.getlist("tag") if t]
            for slug in tag_slugs:
                qs = qs.filter(tags__slug=slug)
            if tag_slugs:
                qs = qs.distinct()
            qs = _apply_custom_field_scope(self.request, qs, "device")
            # Vulnerabilities (#451): ?vuln_priority= / ?vuln_kev= /
            # ?cve_severity=, and the table's column.
            from discovery import host_updates
            from vulnerabilities import host_columns

            qs = host_columns.apply_filters(qs, self.request, "device")
            # ?os_updated_older_than=<days>, and the day of the newest update.
            qs = host_updates.for_list(qs, self.request)
            if self.is_table_view():
                qs = host_columns.annotate(qs, self.request, "device")
            if self.is_table_view() or self.action == "retrieve":
                qs = host_columns.annotate_summary(qs, self.request, "device")
        return qs

    def _cooling_filters(self, qs):
        """``?cooling_method=`` - the device's effective method (its own,
        else its type's, else air) - and ``?cooling_mismatch=1`` - the
        devices whose rack's cooling capability does not take that method
        (``=0`` the rest). Both computed in the query (api.cooling), and
        only when asked for (#434)."""
        from . import cooling
        from .dcim_choices import COOLING_METHOD_CHOICES

        params = self.request.query_params
        method = params.get("cooling_method")
        mismatch = (params.get("cooling_mismatch") or "").lower()
        unconnected = (params.get("cooling_unconnected") or "").lower()
        if not method and not mismatch and not unconnected:
            return qs
        qs = cooling.annotate_devices(qs)
        if method:
            known = [value for value, _label in COOLING_METHOD_CHOICES]
            if method not in known:
                raise ValidationError({"cooling_method": f"One of {', '.join(known)}."})
            qs = qs.filter(cooling_effective=method)
        if mismatch in ("1", "true", "yes"):
            qs = qs.filter(cooling_mismatch=True)
        elif mismatch in ("0", "false", "no"):
            qs = qs.filter(cooling_mismatch=False)
        elif mismatch:
            raise ValidationError({"cooling_mismatch": "1 or 0."})
        if unconnected in ("1", "true", "yes"):
            qs = qs.filter(cooling.unconnected_q())
        elif unconnected and unconnected not in ("0", "false", "no"):
            raise ValidationError({"cooling_unconnected": "1 or 0."})
        return qs

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        _check_unique_name(Device, serializer, tenant, "device")
        serializer.save(tenant=tenant)
        # Stamp the device's components out of its type's templates (a
        # C9300-48P type materialises its 48 interfaces + console + PSU
        # inlets on every new device of the type).
        materialize_device_components(serializer.instance)
        _plan_prtg_on_save(serializer.instance, ("inherit", ""))

    def perform_update(self, serializer):
        _check_unique_name(Device, serializer, self._tenant_or_403(), "device")
        # Stack membership before the save - if the position (or membership)
        # changes, positional interface names ({position} templates) follow.
        old = serializer.instance
        old_in_stack = old.virtual_chassis_id is not None
        old_pos = old.vc_position if old_in_stack else None
        old_prtg = _prtg_state(old)
        serializer.save()
        new = serializer.instance
        _plan_prtg_on_save(new, old_prtg)
        new_in_stack = new.virtual_chassis_id is not None
        new_pos = new.vc_position if new_in_stack else None
        if (old_in_stack, old_pos) != (new_in_stack, new_pos):
            renamed = sync_positional_interface_names(new, old_pos, new_pos)
            # Surfaced by DeviceSerializer.vc_renamed_interfaces so the UI can
            # toast "Renamed N interfaces to position X".
            new._vc_renamed_interfaces = renamed
        # Reconcile monitored services - e.g. a just-set primary IP now gives a
        # target to services that materialised before the device had one.
        from monitoring.service_checks import sync_service_checks

        for svc in new.services.filter(monitored=True):
            sync_service_checks(svc)

    #: Fields that belong to one device. A name range leaves them blank:
    #: ten devices can't share a rack unit, a serial or an IP.
    RANGE_REFUSED_FIELDS = (
        "position", "mount_offset_mm", "din_offset_mm", "serial_number", "asset_tag",
        "vc_position", "primary_ip_id", "secondary_ip_id", "oob_ip_id", "prtg_host",
    )

    @extend_schema(summary="Create devices from a name range", request=DeviceSerializer,
                   responses={201: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["post"], url_path="bulk-create")
    def bulk_create(self, request):
        """The create payload with a ``[a-b]`` range in ``name`` (``DK-RDS-[1-10]``,
        ``[0001-0100]``): one device per name, every other field shared, plus
        optional ``application_group_ids`` and ``profile_ids`` given to each.
        All or nothing - a taken name or a failing device creates none and
        names which. Per-device fields (rack position, serial, IPs…) must be
        blank."""
        from api import applications as app_sync
        from api.application_groups_api import _require_in_scope
        from profiles import engine as profile_engine
        from profiles.models import DeviceProfile

        from .models import ApplicationGroup, ApplicationGroupAssignment, InstalledSoftware
        from .name_range import NAME_RANGE_RE, RANGE_CAP, expand_name_range, range_error
        from .serializers import TenantScopedPrimaryKeyRelatedField

        tenant = self._tenant_or_403()
        raw = request.data
        body = raw.dict() if hasattr(raw, "dict") else dict(raw)
        name = str(body.get("name") or "").strip()
        err = range_error(name)
        if err:
            raise ValidationError({"name": err})
        names = expand_name_range(name)
        if not NAME_RANGE_RE.search(name):
            raise ValidationError({"name": f"Give a range like {name or 'sw'}-[1-10]."})
        if len(names) > RANGE_CAP:  # pragma: no cover - range_error caps it
            raise ValidationError({"name": f"At most {RANGE_CAP} devices at once."})
        busy = [f for f in self.RANGE_REFUSED_FIELDS if body.get(f) not in (None, "")]
        if busy:
            raise ValidationError({
                f: "Leave blank when creating several devices." for f in busy})

        class Extras(serializers.Serializer):
            profile_ids = TenantScopedPrimaryKeyRelatedField(
                source="profiles", queryset=DeviceProfile.objects.all(), many=True,
                required=False)
            application_group_ids = TenantScopedPrimaryKeyRelatedField(
                source="groups", queryset=ApplicationGroup.objects.all(), many=True,
                required=False)

        extras = Extras(data={k: body.pop(k) for k in ("profile_ids", "application_group_ids")
                              if k in body}, context=self.get_serializer_context())
        extras.is_valid(raise_exception=True)
        profiles = extras.validated_data.get("profiles", [])
        groups = extras.validated_data.get("groups", [])
        if len({p.pk for p in profiles}) != len(profiles):
            raise ValidationError({"profile_ids": "A profile is listed twice."})

        taken = sorted(Device.objects.filter(tenant=tenant, name__in=names)
                       .values_list("name", flat=True), key=natural_key)
        if taken:
            shown = ", ".join(taken[:5]) + (f" and {len(taken) - 5} more" if len(taken) > 5 else "")
            raise ValidationError({
                "name": f"Already exists: {shown}.",
                "detail": f"Nothing created: {len(taken)} of {len(names)} names are taken.",
            })

        failed: list[dict] = []
        created: list[Device] = []
        # The numbers beforehand: others go on creating devices meanwhile.
        with numbers.reserved(tenant.pk, {"api.device": len(names)}) as block:
            with transaction.atomic():
                for n in names:
                    ser = self.get_serializer(data={**body, "name": n})
                    if not ser.is_valid():
                        failed.append({"name": n, "errors": ser.errors})
                        continue
                    try:
                        with transaction.atomic():
                            self.perform_create(ser)
                            device = ser.instance
                            self._assert_write_in_site_scope(
                                Response({"id": device.pk}), "add")
                            if groups:
                                before = set(InstalledSoftware.objects.filter(device=device)
                                             .values_list("pk", flat=True))
                                out = app_sync.set_host_groups(groups, device=device)
                                _require_in_scope(
                                    request, ApplicationGroupAssignment,
                                    ApplicationGroupAssignment.objects.filter(
                                        device=device, group_id__in=out["assigned"],
                                    ).values_list("pk", flat=True),
                                    "applicationgroupassignment", "add")
                                made = set(InstalledSoftware.objects.filter(device=device)
                                           .values_list("pk", flat=True))
                                _require_in_scope(request, InstalledSoftware, made - before,
                                                  "installedsoftware", "add")
                            if profiles:
                                for p in profiles:
                                    profile_engine.check_applies(p, device)
                                    needs = [("device", "view"), *profile_engine
                                             .required_permissions(p, device, "assign")]
                                    missing = profile_engine.missing_permissions(
                                        request.user, tenant, needs, device)
                                    if missing:
                                        raise PermissionDenied(profile_engine.missing_text(missing))
                                profile_engine.set_host_profiles(profiles, device, user=request.user)
                    except profile_engine.ProfileError as exc:
                        failed.append({"name": n, "errors": {"profile_ids": [str(exc)]}})
                        continue
                    except ValidationError as exc:
                        failed.append({"name": n, "errors": exc.detail})
                        continue
                    created.append(device)
                if failed:
                    transaction.set_rollback(True)
            block.saved = not failed
        if failed:
            first = failed[0]
            errs = first["errors"] if isinstance(first["errors"], dict) else {
                "non_field_errors": first["errors"]}
            out = {}
            for k, v in errs.items():
                msg = v[0] if isinstance(v, list) and v else v
                out[k] = f"{first['name']}: {msg}"
            out["detail"] = (
                f"Nothing created: {len(failed)} of {len(names)} devices failed "
                f"({', '.join(f['name'] for f in failed[:5])}"
                f"{' …' if len(failed) > 5 else ''})."
            )
            out["failed"] = failed
            return Response(out, status=drf_status.HTTP_400_BAD_REQUEST)
        return Response({
            "count": len(created),
            "results": [{"id": str(d.pk), "name": d.name} for d in created],
        }, status=drf_status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="sync-from-type")
    def sync_from_type(self, request, pk=None):
        """Re-materialise a device from its type's current component templates.

        ``apply=false`` (default) → dry-run: return the name-level diff plus a
        risk summary so the UI can preview before touching anything.
        ``apply=true`` → add missing components; with ``remove_extra=true`` also
        delete components the type no longer defines (destructive - cascades
        cabling / IP links)."""
        from auth_api import rbac
        from .views import _get_active_tenant

        device = self.get_object()
        tenant = _get_active_tenant(request)
        if not rbac.can_act_on(request.user, tenant, "device", "change", device):
            return Response({"detail": "device.change required."}, status=403)
        if device.device_type_id is None:
            return Response(
                {"detail": "This device has no device type to sync from."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )

        diff = diff_device_components(device)
        # Risk: extra interfaces that carry IPs - deleting them drops the links.
        extra_ifaces = diff.get("interfaces", {}).get("extra", [])
        risk = {
            "interfaces_with_ips": (
                device.interfaces.filter(
                    name__in=extra_ifaces, ip_addresses__isnull=False
                ).distinct().count()
                if extra_ifaces else 0
            ),
        }
        apply = bool(request.data.get("apply"))
        remove_extra = bool(request.data.get("remove_extra"))
        if not apply:
            return Response({"applied": False, "diff": diff, "risk": risk})
        result = sync_device_components(device, remove_extra=remove_extra)
        return Response(
            {"applied": True, "diff": diff, "risk": risk, "result": result}
        )

    @action(detail=True, methods=["get"], url_path="ips")
    def ips(self, request, pk=None):
        from auth_api import rbac

        device = self.get_object()
        qs = annotate_dhcp(
            ip_usage.addresses_of("device", device)
            .select_related(*ASSIGNED_IP_RELATED)
            .prefetch_related(TAGS)
        )
        qs = rbac.restrict_queryset(
            qs, request.user, device.tenant, "ipaddress", "view"
        )
        return Response({
            "count": qs.count(),
            "results": IPAddressSerializer(
                qs, many=True, context=self.get_serializer_context()
            ).data,
        })

    @action(detail=True, methods=["get"], url_path="interfaces")
    def interfaces(self, request, pk=None):
        from auth_api import rbac

        device = self.get_object()
        qs = (
            device.interfaces.select_related(
                "device", "vlan", "vrf", "status",
                "parent__device", "lag__device", "bridge__device",
                # The transceiver recorded in the port, read per row.
                "transceiver",
            )
            .prefetch_related(
                TAGS, "children", "lag_members", "tagged_vlans", "mac_addresses",
                assigned_ips_prefetch(request, device.tenant),
                "tunnel_terminations__tunnel",
                # The serializer reads these per row - without them the tab
                # ran extra queries per interface (62 on a Nexus, 500 on a
                # big chassis). Same relations as the interface list.
                "terminations__cable__status", "reservations", *FAR_END_PREFETCH,
            )
            .order_by(NATURAL_NAME)
        )
        qs = rbac.restrict_queryset(
            qs, request.user, device.tenant, "interface", "view"
        )
        return Response({
            "count": qs.count(),
            "results": InterfaceSerializer(
                qs, many=True, context={"request": request}
            ).data,
        })

    @extend_schema(parameters=[MAP_INCLUDE_PARAMETER])
    @action(detail=True, methods=["get"], url_path="map")
    def map(self, request, pk=None):
        """Device-level topology: trace through any patch panels and show the
        chain of devices reached, collapsing front/rear ports away."""
        from .topology_views import device_scope_q, device_trace_map, map_include
        dev = self.get_object()
        return Response(device_trace_map(
            dev, scope_q=device_scope_q(request.user, dev.tenant),
            include=map_include(request), request=request,
        ))

    @action(detail=True, methods=["get"], url_path="paths")
    def paths(self, request, pk=None):
        from .topology_views import device_paths, viewable_device_ids
        dev = self.get_object()
        return Response(device_paths(
            dev, viewable_ids=viewable_device_ids(request.user, dev.tenant)
        ))


class NameRangeCreateMixin:
    """Fan a ``[a-b]`` range in a created component's name out into one row
    per name - server-side, so the API means the same as the dialogs.

    Names the client already expanded contain no range, so a fanning client
    stays a harmless N single creates. The response body is the FIRST row.
    "[5-5]" is a range of one; a range that can't be expanded is refused, so
    no name is ever stored with its brackets (#335).
    """

    def perform_create(self, serializer):
        from django.db import transaction

        from .name_range import NAME_RANGE_RE, expand_name_range, range_error

        name = serializer.validated_data.get("name") or ""
        names = expand_name_range(name)
        if any(NAME_RANGE_RE.search(n) for n in names):
            raise ValidationError(
                {"name": range_error(name) or "Only one [a-b] range per name."}
            )
        if names == [name]:
            return self._create_one(serializer)
        model = serializer.Meta.model
        scope_field = getattr(self, "bulk_name_scope_field", None) or (
            "device_type_id" if hasattr(model, "device_type") else "device_id"
        )
        scope_value = serializer.validated_data.get(
            scope_field.removesuffix("_id")
        )
        clash = model.objects.filter(
            **{scope_field.removesuffix("_id"): scope_value},
            name__in=names,
        ).values_list("name", flat=True)
        if clash:
            raise ValidationError(
                {"name": f"Already exists: {', '.join(sorted(clash)[:5])}."}
            )
        first = None
        base = dict(serializer.validated_data)
        with transaction.atomic():
            for i, n in enumerate(names):
                # A fresh save per name through the same validated data - tags
                # and custom fields ride along like any single create.
                serializer.instance = None
                serializer.validated_data["name"] = n
                self._range_row(serializer.validated_data, base, i)
                self._create_one(serializer)
                first = first or serializer.instance
        serializer.instance = first

    def _range_row(self, data, base, i) -> None:
        """Adjust row ``i`` of a range before it is saved. ``base`` is the
        validated data as posted. Default: every row is the same but its name."""

    def _create_one(self, serializer):
        """One row. Subclasses with their own save logic override THIS, not
        perform_create - the range fan-out has to wrap whatever they do."""
        super().perform_create(serializer)


_MACSEC_DETAIL_KEYS = ("macsec_cipher", "macsec_keychain_id", "macsec_replay_window")


def _interface_list_prefetch():
    """The interface list's prefetches with its reverse relations as plain
    lists (api.listed, #483): the same queries, without a related manager
    and its queryset clone per row and relation."""
    t = listed.attr("terminations")
    return (
        *(
            Prefetch(rel, queryset=Interface.objects.select_related("device"))
            for rel in ("parent", "lag", "bridge")
        ),
        TAGS,
        listed.prefetch(
            "terminations", CableTermination.objects.select_related("cable__status"),
        ),
        *(f"{t}__{path.removeprefix('terminations__')}" for path in FAR_END_PREFETCH),
        listed.prefetch(
            "reservations", PortReservation.objects.select_related("claimed_by"),
        ),
        listed.prefetch("children", Interface.objects.only("id", "parent_id")),
        listed.prefetch("lag_members", Interface.objects.only("id", "lag_id")),
        listed.prefetch("tagged_vlans", VLAN.objects.select_related("zone")),
        listed.prefetch("mac_addresses"),
        listed.prefetch(
            "tunnel_terminations", TunnelTermination.objects.select_related("tunnel"),
        ),
        # The transceiver recorded in the port (InventoryItem.interface).
        "transceiver",
    )


class InterfaceViewSet(
    TableListMixin, NameRangeCreateMixin, ComponentBulkMixin, TenantScopedViewSet,
):
    """Interfaces have no direct tenant FK - scope via device.tenant."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}

    # Server paging, sorting, facets and the slim row (#482, #487).
    table_spec = list_specs.INTERFACE_TABLE

    bulk_str_fields = (
        "type", "mode", "speed", "duplex", "description",
        "lag_protocol", "lacp_mode", "lacp_rate", "lag_mode", "lag_hash_policy",
        "macsec_cipher",
    )
    bulk_bool_fields = (
        "enabled", "mgmt_only", "mark_connected", "is_uplink", "never_uplink",
        "macsec_enabled", "stack_port",
    )
    bulk_int_fields = ("mtu", "lag_min_links", "lag_miimon", "macsec_replay_window")
    bulk_fk_fields = {
        "vlan_id": VLAN, "vrf_id": VRF, "status_id": Status,
        "macsec_keychain_id": RoutingKeychain,
    }
    bulk_name_scope_field = "device_id"

    def normalize_bulk_updates(self, updates):
        # Mirrors Interface.save(): virtual, bridge and aggregate types are
        # virtual, and LACP knobs only mean something under LACP.
        from .dcim_choices import VIRTUAL_INTERFACE_TYPES

        # Uplink Always and Never exclude each other (#284): setting one
        # clears the other; asking for both is refused, as the form does.
        if updates.get("is_uplink") and updates.get("never_uplink"):
            raise ValidationError(
                {"never_uplink": "A port can't be both always and never an uplink."}
            )
        if updates.get("is_uplink"):
            updates["never_uplink"] = False
        elif updates.get("never_uplink"):
            updates["is_uplink"] = False
        if updates.get("type") in VIRTUAL_INTERFACE_TYPES:
            updates["virtual"] = True
        if str(updates.get("lag_protocol", "")).lower() == "static":
            updates["lag_protocol"] = ""
        if updates.get("lag_mode") == "802.3ad":
            updates["lag_protocol"] = "lacp"
        elif updates.get("lag_mode") and updates.get("lag_protocol") == "lacp":
            raise ValidationError(
                {"lag_mode": "LACP runs in 802.3ad mode. Pick 802.3ad, or clear "
                             "the protocol for a static bond."}
            )
        if "lag_protocol" in updates and updates["lag_protocol"] != "lacp":
            updates["lacp_mode"] = ""
            updates["lacp_rate"] = ""
        if "speed" in updates:
            from .speed import normalize_speed

            updates["speed"] = normalize_speed(updates["speed"] or "")
        # MACsec off clears its settings, as Interface.save does; setting
        # them while turning it off is refused, as the form does.
        if updates.get("macsec_enabled") is False:
            for key in _MACSEC_DETAIL_KEYS:
                if updates.get(key) not in (None, ""):
                    raise ValidationError({key: "Turn MACsec on to set this."})
            updates["macsec_cipher"] = ""
            updates["macsec_keychain_id"] = None
            updates["macsec_replay_window"] = None
        return updates

    def check_bulk_rows(self, rows, updates):
        # Setting a MACsec detail without turning MACsec on in the same edit
        # only works where it is already on.
        if updates.get("macsec_enabled") is not None:
            return
        for key in _MACSEC_DETAIL_KEYS:
            if updates.get(key) in (None, ""):
                continue
            off = [r.name for r in rows if not r.macsec_enabled]
            if off:
                raise ValidationError({
                    key: "Turn MACsec on to set this. Off on: "
                         + ", ".join(off[:5]) + ("…" if len(off) > 5 else "")
                })
    bulk_tags = True

    queryset = (
        Interface.objects.select_related("device", "vlan", "vrf", "status", "macsec_keychain")
        # The parent, LAG and bridge (with their devices) are prefetched, not
        # joined: joined, Postgres joined every interface in the tenant to
        # them before it could sort and take one page (#298). Most rows have
        # none of the three; a page that does pays one small query each.
        .prefetch_related(
            *(
                Prefetch(rel, queryset=Interface.objects.select_related("device"))
                for rel in ("parent", "lag", "bridge")
            ),
            TAGS, "terminations__cable__status", "reservations", "children",
            "lag_members", "tagged_vlans", "mac_addresses",
            "tunnel_terminations__tunnel", "transceiver",
            *FAR_END_PREFETCH,
        )
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = InterfaceSerializer
    pagination_class = StandardPagination
    tenant_field = None
    # Extends the mixin's map: dropping its keys left bulk-clone needing only
    # ``change`` instead of ``add``.
    rbac_action_map = {
        **ComponentBulkMixin.rbac_action_map,
        "bulk_create": "add", "reset": "change",
    }

    def get_serializer_class(self):
        if self.action == "list" and self.request and self.request.query_params.get("picker") == "1":
            return InterfacePickerSerializer
        return InterfaceSerializer

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        if self.action in ("table_facets", "table_ids") or (
            self.is_table_view() and not self.table_uses_full_queryset()
        ):
            # The slim row and the rail: what the table reads, no far ends
            # or addresses (#487).
            qs = list_specs.interface_table_rows().filter(device__tenant=tenant)
            qs = self.table_include_needs(qs)
        else:
            base = self.queryset
            if self.action == "list":
                # A page reads its reverse relations as plain lists (#483).
                base = base.prefetch_related(None).prefetch_related(*_interface_list_prefetch())
            # Each row's addresses, cut to the caller's IP view scope.
            qs = base.filter(device__tenant=tenant).prefetch_related(
                assigned_ips_prefetch(self.request, tenant)
            )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(device__name__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            device_id = self.request.query_params.get("device")
            if device_id:
                qs = qs.filter(device_id=device_id)
            # Every member's ports at once - the parent/LAG/bridge pickers
            # offer the whole stack (#145).
            vc_id = self.request.query_params.get("virtual_chassis")
            if vc_id:
                qs = qs.filter(device__virtual_chassis_id=vc_id)
            # `type=lag` feeds the LAG picker (aggregates only); `lag=<id>`
            # lists a bundle's members.
            itype = self.request.query_params.get("type")
            if itype:
                qs = qs.filter(type=itype)
            lag_id = self.request.query_params.get("lag")
            if lag_id:
                qs = qs.filter(lag_id=lag_id)
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        device = serializer.validated_data.get("device") or (
            serializer.instance.device if serializer.instance else None
        )
        if device is None or device.tenant_id != tenant.id:
            raise ValidationError({"device_id": "Pick a device in the current tenant."})
        name = serializer.validated_data.get("name") or (
            serializer.instance.name if serializer.instance else ""
        )
        clash = Interface.objects.filter(device=device, name=name)
        if serializer.instance is not None:
            clash = clash.exclude(pk=serializer.instance.pk)
        if clash.exists():
            raise ValidationError({"name": "This device already has an interface with that name."})

    def _create_one(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()
        forget_visible(serializer.instance)

    @action(detail=True, methods=["get"], url_path="ips")
    def ips(self, request, pk=None):
        """IPs assigned to this interface - backs the IP section on the
        interface detail page."""
        iface = self.get_object()  # tenant-scoped via device__tenant
        qs = annotate_dhcp(
            IPAddress.objects.filter(
                assigned_interface=iface, tenant=iface.device.tenant
            )
            .select_related(*ASSIGNED_IP_RELATED)
            .prefetch_related(TAGS)
            .order_by("ip_address")
        )
        from auth_api import rbac

        qs = rbac.restrict_queryset(
            qs, request.user, iface.device.tenant, "ipaddress", "view"
        )
        return Response({
            "count": qs.count(),
            "results": IPAddressSerializer(
                qs, many=True, context={"request": request}
            ).data,
        })

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="parts")
    def parts(self, request, pk=None):
        """The 3D parts this port shows - its transceiver and the cord in it
        (api.port_plugs.port_parts) - for the interface page's thumbnail."""
        from .port_plugs import port_parts

        iface = self.get_object()  # tenant-scoped via device__tenant
        return Response(port_parts(iface, request.user, iface.device.tenant))

    @action(detail=True, methods=["get"], url_path="lag")
    def lag(self, request, pk=None):
        """A bundle at a glance: the aggregate's members as full interface
        rows, plus what only makes sense across them - capacity, the far-end
        aggregate(s) the members land on, and the min-links verdict. A
        non-aggregate answers the same shape with no members."""
        from .speed import fmt_speed, speed_mbps

        iface = self.get_object()
        members = list(self.get_queryset().filter(lag=iface))
        rows = InterfaceSerializer(
            members, many=True, context=self.get_serializer_context()
        ).data
        parsed = [v for v in (speed_mbps(m.speed) for m in members) if v]
        capacity = sum(parsed) if parsed else None

        # Direct cables only: a member landing on a patch panel or left
        # uncabled counts as unpaired - the trace answers the panel case.
        own = {
            t.interface_id: t
            for t in CableTermination.objects.filter(
                interface__in=members
            ).select_related("cable")
        }
        far: dict = {}
        if own:
            for t in (
                CableTermination.objects.filter(cable__in=[t.cable for t in own.values()])
                .exclude(pk__in=[t.pk for t in own.values()])
                .select_related("interface__lag__device")
            ):
                far[t.cable_id] = t.interface
        peers: dict[str, dict] = {}
        unpaired: list[str] = []
        for m in members:
            t = own.get(m.id)
            end = far.get(t.cable_id) if t else None
            if end is None or end.lag_id is None:
                unpaired.append(m.name)
                continue
            p = peers.setdefault(str(end.lag_id), {
                "id": str(end.lag_id),
                "name": end.lag.name,
                "device": {"id": str(end.lag.device_id), "name": end.lag.device.name},
                "members": 0,
            })
            p["members"] += 1
        return Response({
            "count": len(members),
            "results": rows,
            "capacity_mbps": capacity,
            "capacity": fmt_speed(capacity) if capacity else "",
            "unparsed_speeds": len(members) - len(parsed),
            "min_links": iface.lag_min_links,
            "degraded": (
                iface.lag_min_links is not None and len(members) < iface.lag_min_links
            ),
            "peers": sorted(
                peers.values(),
                key=lambda p: (natural_key(p["device"]["name"]), natural_key(p["name"])),
            ),
            "unpaired": unpaired,
            "mixed_peers": len(peers) > 1,
        })

    @action(detail=False, methods=["post"], url_path="reset")
    def reset(self, request):
        """POST ``{ids, dry_run?}``: put interfaces back to what their device
        type says (#632). With ``dry_run`` only what would change. Cable, IP
        addresses, MAC, status and tags stay (:mod:`api.port_reset`)."""
        from . import port_reset

        ids = bulk_ids(request, MAX_IDS)
        dry_run = request.data.get("dry_run", False)
        if not isinstance(dry_run, bool):
            raise ValidationError({"dry_run": "true or false."})
        rows = self.get_queryset().filter(pk__in=ids).select_related(None).prefetch_related(None)
        rows = rows.select_related(
            "device__device_type", "module_template", "vlan", "vrf", "lag", "bridge",
            "macsec_keychain",
        ).prefetch_related("tagged_vlans", "device__device_type__interface_templates")
        with transaction.atomic():
            rows = list(rows.select_for_update(of=("self",)).order_by("pk"))
            if dry_run:
                rows.sort(key=lambda r: (r.device.name, natural_key(r.name)))
                return Response({"dry_run": True, "ports": port_reset.plan(rows)})
            done = port_reset.apply(rows)
            self._assert_bulk_write_in_site_scope([r.pk for r in rows], action="change")
        return Response({"updated": done})

    @action(detail=False, methods=["post"], url_path="bulk-create")
    def bulk_create(self, request):
        """Create many interfaces on one device at once.

        Body: ``{device_id, names:[...], speed?, mtu?, enabled?, vlan_id?,
        tag_ids?}``. Names that already exist on the device are skipped (not an
        error). The frontend expands a pattern like ``eth[0-47]`` into names.
        """
        tenant = self._tenant_or_403()
        data = request.data
        device_id = data.get("device_id")
        names = data.get("names") or []
        if not device_id:
            raise ValidationError({"device_id": "Pick a device."})
        if not isinstance(names, list) or not names:
            raise ValidationError({"names": "Provide at least one interface name."})
        if len(names) > 512:
            raise ValidationError({"names": "Too many at once (max 512)."})
        device = Device.objects.filter(pk=device_id, tenant=tenant).first()
        if device is None:
            raise ValidationError({"device_id": "Pick a device in the current tenant."})
        # This raw path bypasses create(), so authorize the saved rows inside
        # the same transaction. That enforces both site scope and arbitrary add
        # constraints, not just the target device's site.
        from auth_api import rbac as _rbac

        mtu = data.get("mtu")
        if mtu in ("", None):
            mtu = None
        else:
            try:
                mtu = int(mtu)
            except (TypeError, ValueError):
                raise ValidationError({"mtu": "Must be a number."})
        speed = text_of(data, "speed")
        enabled = bool(data.get("enabled", True))
        vlan_id = data.get("vlan_id") or None
        # This raw path bypasses the tenant-scoped serializer field - validate
        # the VLAN belongs to the active tenant (issue #59 FK smuggling).
        if vlan_id and not VLAN.objects.filter(pk=vlan_id, tenant=tenant).exists():
            raise ValidationError({"vlan_id": "Not found in this tenant."})
        # Ids only, of tags this tenant may use - the tag manager would take a
        # string as the name of a new, tenant-less tag (#456).
        from .serializers import resolve_tag_ids

        tags = resolve_tag_ids(request, data.get("tag_ids") or [])

        existing = set(device.interfaces.values_list("name", flat=True))
        created, created_ids, skipped = [], [], []
        with transaction.atomic():
            for raw in names:
                nm = str(raw).strip()
                if not nm or nm in existing:
                    skipped.append(nm)
                    continue
                existing.add(nm)
                iface = Interface.objects.create(
                    device=device, name=nm, speed=speed, mtu=mtu,
                    enabled=enabled, vlan_id=vlan_id,
                )
                if tags:
                    iface.tags.add(*tags)
                created.append(nm)
                created_ids.append(iface.pk)
            allowed = _rbac.restrict_queryset(
                Interface.objects.filter(pk__in=created_ids),
                request.user,
                tenant,
                "interface",
                "add",
            ).count()
            if allowed != len(created_ids):
                raise PermissionDenied(
                    "One or more interfaces are outside your permission scope."
                )
        return Response(
            {"created": len(created), "created_names": created, "skipped": skipped},
            status=drf_status.HTTP_200_OK,
        )

    @extend_schema(parameters=[MAP_INCLUDE_PARAMETER])
    @action(detail=True, methods=["get"], url_path="trace")
    def trace(self, request, pk=None):
        from .trace import trace as run_trace
        from .topology_views import device_scope_q, map_include, trace_device_graph
        iface = self.get_object()
        graph = run_trace([("interface", iface)])
        return Response({
            "origin": {"type": "interface", "id": str(iface.id)},
            "device_graph": trace_device_graph(
                iface.device.tenant, graph,
                scope_q=device_scope_q(request.user, iface.device.tenant),
                include=map_include(request), request=request,
            ),
            **graph,
        })


class MACAddressViewSet(TenantScopedViewSet):
    """First-class MAC address objects. Filter by ``?interface=``, ``?device=``,
    or ``?search=`` (MAC substring)."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device", "interface_id": "interface"}

    queryset = (
        MACAddress.objects.select_related("assigned_interface__device")
        .prefetch_related(TAGS)
        .order_by("mac_address")
    )
    serializer_class = MACAddressSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request:
            return qs
        p = self.request.query_params
        if p.get("interface"):
            qs = qs.filter(assigned_interface_id=p["interface"])
        if p.get("device"):
            qs = qs.filter(assigned_interface__device_id=p["device"])
        search = p.get("search", "").strip()
        if search:
            qs = qs.filter(mac_address__icontains=search.lower())
        return restrict_for_view(self, qs)

    def _refuse_duplicate_in_owned_range(self, serializer):
        """A MAC inside a range this tenant owns is handed out once.

        The next-free probe writes nothing, so two operators with the dialog
        open got the same address and both saved it (#222). The table itself
        allows one MAC on several interfaces - a virtual MAC can be shared -
        so this applies only inside an owned range, under a lock on the range
        row so two saves at the same moment are decided one after the other.
        """
        from .oui import mac_in_use, next_free_mac, owning_range

        tenant = self._tenant_or_403()
        data = serializer.validated_data
        instance = serializer.instance
        mac = data.get("mac_address", getattr(instance, "mac_address", ""))
        iface = data.get(
            "assigned_interface", getattr(instance, "assigned_interface", None)
        )
        rng = owning_range(tenant, mac, lock=True)
        if rng is None:
            return
        if mac_in_use(
            tenant, mac,
            exclude_pk=instance.pk if instance is not None else None,
            interface_id=iface.pk if iface is not None else None,
        ):
            nxt = next_free_mac(rng, tenant)
            hint = f" The next free address is {nxt}." if nxt else " The range is full."
            raise ValidationError({"mac_address": (
                f"{mac} is already in use, and it is in the "
                f"{rng.display_prefix} range this organisation hands out once.{hint}"
            )})

    def perform_create(self, serializer):
        from django.db import transaction

        with transaction.atomic():
            self._refuse_duplicate_in_owned_range(serializer)
            super().perform_create(serializer)

    def perform_update(self, serializer):
        from django.db import transaction

        with transaction.atomic():
            self._refuse_duplicate_in_owned_range(serializer)
            super().perform_update(serializer)


def validate_cable_rows(rows, make):
    """Validate cable payloads for a create of several at once (#454):
    ``make(row)`` gives each row's serializer. A port named by two rows is
    refused as well. Answers ``(serializers, errors)`` - one error object
    per row, in order, ``{}`` for a row that was fine."""
    sers, errors = [], []
    seen: dict = {}
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append({"non_field_errors": ["Expected a cable object."]})
            continue
        ser = make(row)
        if not ser.is_valid():
            errors.append(ser.errors)
            continue
        err = {}
        for side in ("a", "b"):
            for kind, obj in ser.validated_data[f"_{side}"]:
                first = seen.setdefault((kind, obj.pk), i)
                if first != i:
                    err[side] = [f"{obj} is already in cable {first + 1}."]
        errors.append(err)
        sers.append(ser)
    return sers, errors


class CableTypeViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    """Cable types (#644) - local or global under enhanced site separation,
    as device types are."""

    queryset = (
        CableType.objects.select_related("manufacturer")
        .prefetch_related(TAGS, "parts").order_by(NATURAL_NAME)
    )
    serializer_class = CableTypeSerializer
    pagination_class = StandardPagination
    rbac_action_map = {"search": "view"}

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return CableTypeMiniSerializer
        return CableTypeSerializer

    def get_queryset(self):
        from .topology_views import _uuid_param

        qs = super().get_queryset()
        if self.request:
            params = self.request.query_params
            s = params.get("search", "").strip()
            if s:
                qs = qs.filter(
                    Q(name__icontains=s) | Q(manufacturer__name__icontains=s)
                    | Q(description__icontains=s) | cf_text_q(qs.model, s)
                    | Exists(CableTypePart.objects.filter(
                        cable_type=OuterRef("pk"), part_number__icontains=s))
                )
            manufacturer = _uuid_param(params, "manufacturer")
            if manufacturer:
                qs = qs.filter(manufacturer_id=manufacturer)
            medium = params.get("medium")
            if medium:
                qs = qs.filter(medium=medium)
        if self.get_serializer_class() is CableTypeSerializer and self.action != "search":
            qs = qs.annotate(cable_count_annotated=_visible_n(self, "cables"))
        return restrict_for_view(self, qs)

    @extend_schema(
        parameters=[
            OpenApiParameter("q", OpenApiTypes.STR,
                             description="Name, maker, part number, medium, color and "
                                         "length in any order: cat6a blue 2"),
            OpenApiParameter("limit", OpenApiTypes.INT, description="At most 100, 50 without."),
            OpenApiParameter("usable_at", OpenApiTypes.UUID,
                             description="Only what a cable at this site may have."),
            OpenApiParameter("port", OpenApiTypes.STR, many=True,
                             description="A port of the cable, as interface:<id>. With one or "
                                         "more, only the types a cable between them may have."),
        ],
        responses=OpenApiTypes.OBJECT,
        summary="Find a cable type, color and length at once",
    )
    @action(detail=False, methods=["get"], url_path="search")
    def search(self, request):
        """The choices for one search text, best first: ``{results: [{id,
        cable_type: {id, name}, label, manufacturer, part_number, medium,
        color, length, length_unit, fiber_count, recent}]}`` - one for each
        "Sold in" row and one for each type itself. ``recent`` marks what the
        newest cables use (api.cable_types)."""
        from . import cable_types
        from .cable_scope import restrict_cables

        tenant = _get_active_tenant(request)
        try:
            limit = min(max(int(request.query_params.get("limit", 50)), 1), 100)
        except ValueError:
            raise ValidationError({"limit": "A number."}) from None
        ports = []
        for raw in request.query_params.getlist("port"):
            kind, _, pk = raw.partition(":")
            try:
                ports.append((kind, uuid.UUID(pk)))
            except ValueError:
                kind = ""
            if kind not in CableTermination.POINT_FIELDS:
                raise ValidationError({"port": "A kind of port and its id: interface:<id>."})
        types = self.get_queryset()
        if ports:
            types = cable_types.usable_with(types, ports, tenant)
        cables = restrict_cables(
            Cable.objects.filter(tenant=tenant), request.user, tenant, "view")
        return Response({"results": cable_types.search(
            types, cables, request.query_params.get("q", ""), limit)})

    def perform_create(self, serializer):
        _check_unique_name(CableType, serializer, self._tenant_or_403(), "cable type")
        super().perform_create(serializer)

    def perform_update(self, serializer):
        _check_unique_name(CableType, serializer, self._tenant_or_403(), "cable type")
        site = serializer.validated_data.get("owning_site")
        if site is not None and site.pk != serializer.instance.owning_site_id:
            self._refuse_cables_away(serializer.instance, site, "owning_site_id")
        super().perform_update(serializer)

    def check_locality_change(self, obj, site) -> None:
        if site is not None:
            self._refuse_cables_away(obj, site, "site_id")

    def _refuse_cables_away(self, obj, site, key) -> None:
        """A cable has no site of its own, so ``local_use`` does not see it."""
        from . import local_use
        from .cable_types import cables_away

        if not local_use.applies(_get_active_tenant(self.request)):
            return
        n = cables_away(obj, site.pk)
        if n:
            raise ValidationError({key: f"{n} cable{'s' if n != 1 else ''} of this type "
                                        f"{'have' if n != 1 else 'has'} no end at {site.name}."})

    def destroy(self, request, *args, **kwargs):
        from .cable_types import in_use

        n = self.get_object().cables.count()
        if n:
            return Response({"detail": in_use(n)}, status=drf_status.HTTP_409_CONFLICT)
        return super().destroy(request, *args, **kwargs)


class TrayTypeViewSet(CatalogLocalityMixin, TenantScopedViewSet):
    """Tray types (#645) - local or global under enhanced site separation, as
    cable types are. Filters: ``?search=``, ``?usable_at=<site>``,
    ``?default_for=<floor plan>`` (the one a new tray there gets)."""

    queryset = TrayType.objects.prefetch_related(TAGS).order_by(NATURAL_NAME)
    serializer_class = TrayTypeSerializer
    pagination_class = StandardPagination
    rbac_action_map = {"apply": "view"}

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return TrayTypeMiniSerializer
        return TrayTypeSerializer

    def get_queryset(self):
        from .topology_views import _uuid_param

        qs = super().get_queryset()
        if self.request:
            params = self.request.query_params
            s = params.get("search", "").strip()
            if s:
                qs = qs.filter(
                    Q(name__icontains=s) | Q(kind__icontains=s)
                    | Q(description__icontains=s) | cf_text_q(qs.model, s)
                )
            plan_id = _uuid_param(params, "default_for")
            if plan_id:
                from auth_api import rbac

                from .tray_types import default_for

                tenant = _get_active_tenant(self.request)
                plan = rbac.restrict_queryset(
                    FloorPlan.objects.filter(pk=plan_id, tenant=tenant),
                    self.request.user, tenant, "floorplan", "view",
                ).select_related("location").first()
                found = default_for(plan) if plan is not None else None
                qs = qs.filter(pk=found.pk) if found is not None else qs.none()
        if self.get_serializer_class() is TrayTypeSerializer:
            qs = qs.annotate(tray_count_annotated=_visible_n(self, "trays"))
        return restrict_for_view(self, qs)

    def perform_create(self, serializer):
        _check_unique_name(TrayType, serializer, self._tenant_or_403(), "tray type")
        super().perform_create(serializer)

    def perform_update(self, serializer):
        _check_unique_name(TrayType, serializer, self._tenant_or_403(), "tray type")
        super().perform_update(serializer)

    def check_locality_change(self, obj, site) -> None:
        # The default of one site is not meant for another, or for them all.
        if getattr(site, "pk", None) != obj.owning_site_id:
            obj.is_default = False

    @extend_schema(
        request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT,
        summary="Use a tray type on its trays again",
        description="`{trays?: [id], dry_run?}`. Without `trays`: those with nothing changed by "
        "hand. Answers `{trays: [{id, name, floor_plan, changes, by_hand, may_change}], changed, "
        "hidden_tray_count}`: per tray what differs from the type, and what of that was changed "
        "on the tray since it got the type. `dry_run` writes nothing. Lanes go to the whole run "
        "of a tray. Needs `change` on each tray.",
    )
    @action(detail=True, methods=["post"], url_path="apply")
    def apply(self, request, pk=None):
        from . import tray_types

        return Response(tray_types.apply(
            self.get_object(), request.data, request.user, self._tenant_or_403()))


class CableViewSet(TableListMixin, BulkEditMixin, TenantScopedViewSet):
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}
    # Server paging, sorting, facets and the slim row (#482, #487).
    table_spec = list_specs.CABLE_TABLE
    queryset = (
        Cable.objects.select_related("status", "cable_type").prefetch_related(
            "terminations__interface__device",
            "terminations__front_port__device",
            "terminations__rear_port__device",
            "terminations__console_port__device",
            "terminations__console_server_port__device",
            "terminations__power_port__device",
            "terminations__power_outlet__device",
            "terminations__aux_port__device",
            # A power feed hangs off a panel, not a device - the read shape
            # names the panel, so prefetch it like the device-side kinds.
            "terminations__power_feed__power_panel",
            # Same for a circuit end: it names its circuit, not a device.
            "terminations__circuit_termination__circuit",
            "ways__rack",
            TAGS,
        ).order_by("-created_at")
    )
    serializer_class = CableSerializer
    pagination_class = StandardPagination
    # Tenant + termination validation live in CableSerializer; the base
    # perform_create stamps the tenant (passed into serializer.create).
    rbac_action_map = {**BulkEditMixin.rbac_action_map, "bulk_create": "add"}
    bulk_edit = BulkEditSpec(
        fields=("cable_type_id", "status_id", "color", "description"), custom_fields=True)
    #: Most cables one bulk-create may carry - a few full patch panels.
    BULK_CREATE_MAX = 256

    def get_queryset(self):
        from auth_api.drf import _action_for

        from .cable_scope import restrict_cables
        from .topology_views import _uuid_param

        qs = super().get_queryset()
        tenant = _get_active_tenant(self.request) if self.request else None
        if tenant is not None:
            qs = restrict_cables(
                qs, self.request.user, tenant, _action_for(self, self.request)
            )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = (qs.filter(label__icontains=s)
                      | qs.filter(description__icontains=s)
                      | qs.filter(type__icontains=s)
                      | qs.filter(cable_type__name__icontains=s)
                      | qs.filter(terminations__interface__name__icontains=s)
                      | qs.filter(terminations__interface__device__name__icontains=s)
                      | qs.filter(terminations__front_port__name__icontains=s)
                      | qs.filter(terminations__rear_port__name__icontains=s)) | qs.filter(cf_text_q(qs.model, s))
            device_id = self.request.query_params.get("device")
            if device_id:
                # Every kind of end on the device - a PDU's power cords and
                # StackPower cables too, not only interfaces and panel ports.
                from .cable_points import on_device_q

                try:
                    device_id = str(uuid.UUID(device_id))
                except ValueError as exc:
                    raise ValidationError({"device": "Not an id."}) from exc
                qs = qs.filter(Exists(CableTermination.objects.filter(
                    on_device_q([device_id]), cable_id=OuterRef("pk"))))
            type_id = _uuid_param(self.request.query_params, "cable_type")
            if type_id:
                qs = qs.filter(cable_type_id=type_id)
            # "What lands on this feed" - the power feed detail page's
            # Terminations tab. Site-level power has no device to filter by.
            feed_id = self.request.query_params.get("power_feed")
            if feed_id:
                qs = qs.filter(terminations__power_feed_id=feed_id)
            # The cables with a recorded way through one rack pathway - the
            # rack's Pathways tab links here (api.cable_ways).
            from .topology_views import _uuid_param

            tray = _uuid_param(self.request.query_params, "tray")
            if tray:
                # The cables of a tray, for its page - of one the reader may view.
                from auth_api import rbac

                trays = rbac.restrict_queryset(
                    FloorPlanTray.objects.filter(pk=tray, floor_plan__tenant=tenant),
                    self.request.user, tenant, "floorplantray", "view")
                qs = qs.filter(pk__in=FloorPlanTray.cables.through.objects.filter(
                    floorplantray__in=trays.values("pk")).values("cable"))
            pathway = self.request.query_params.get("pathway")
            if pathway:
                try:
                    pathway = str(uuid.UUID(pathway))
                except ValueError as exc:
                    raise ValidationError({"pathway": "Not an id."}) from exc
                qs = qs.filter(ways__state="recorded",
                               ways__hops__contains=[{"pathway": pathway}])
            vnet = self.request.query_params.get("pve_vnet")
            if vnet is not None and vnet != "":
                qs = qs.filter(pve_vnet=vnet.strip())
            # ?fiber=1: the fibre cables only (an smf*/mmf* type), the
            # Fibre cables page.
            if self.request.query_params.get("fiber") in ("1", "true"):
                from .fiber_colors import _FIBER_PREFIXES

                fibre = Q()
                for prefix in _FIBER_PREFIXES:
                    fibre |= Q(type__startswith=prefix)
                qs = qs.filter(fibre)
        return qs.distinct()

    def _assert_write_in_site_scope(self, response, action):
        from .cable_scope import can_act_on_cable

        super()._assert_write_in_site_scope(response, action)
        if self.request.user.is_superuser:
            return
        tenant = self._tenant_or_403()
        pk = (response.data or {}).get("id") if hasattr(response, "data") else None
        cable = Cable.objects.filter(pk=pk, tenant=tenant).first() if pk else None
        if not can_act_on_cable(self.request.user, tenant, action, cable):
            # The code lets the cable form offer Propose link for this
            # refusal only, not for any other 403.
            raise PermissionDenied({
                "detail": "Your cable permission does not cover every termination site.",
                "code": "cable_other_site",
            })

    def normalize_bulk_updates(self, updates):
        # A type brings its medium, and an edited cable is no longer one an
        # auto-connect manages - as CableSerializer.update writes them.
        if updates.get("cable_type_id"):
            updates["type"] = CableType.objects.get(pk=updates["cable_type_id"]).medium
        if updates:
            updates.update(auto_source="", auto_chassis_id=None)
        return updates

    def bulk_row_updates(self, rows, updates):
        """The type's fibres, for the cables that have none yet, and none
        with a type that isn't fibre."""
        from .fiber_colors import is_fiber_type

        if not updates.get("cable_type_id"):
            return {}
        cable_type = CableType.objects.get(pk=updates["cable_type_id"])
        if not is_fiber_type(cable_type.medium):
            return {c.pk: {"fiber_count": None} for c in rows if c.fiber_count is not None}
        fibres = cable_type.fiber_count
        if fibres is None:
            return {}
        return {c.pk: {"fiber_count": fibres} for c in rows
                if c.fiber_count is None and str(c.cable_type_id) != str(updates["cable_type_id"])}

    @action(detail=False, methods=["post"], url_path="bulk-create")
    def bulk_create(self, request):
        """Create several cables in one all-or-nothing request (#454).

        Body: ``{"cables": [<cable payload>, ...]}`` - each item is exactly
        what ``POST /api/cables/`` takes and is validated the same way. A port
        named by two items is refused as well. Any error writes nothing and
        answers 400 with ``cables``: one error object per item, in order
        (``{}`` for an item that was fine). Success answers 201 with
        ``{created, results}``.
        """
        from types import SimpleNamespace

        self._tenant_or_403()
        data = request.data if isinstance(request.data, dict) else {}
        rows = data.get("cables")
        if not isinstance(rows, list) or not rows:
            raise ValidationError({"cables": "Send at least one cable."})
        if len(rows) > self.BULK_CREATE_MAX:
            raise ValidationError(
                {"cables": f"Too many at once (max {self.BULK_CREATE_MAX})."}
            )

        sers, errors = validate_cable_rows(rows, lambda row: self.get_serializer(data=row))
        if any(errors):
            return Response(
                {"detail": "Nothing was created - fix the marked cables.",
                 "cables": errors},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )

        created = []
        with transaction.atomic():
            for ser in sers:
                self.perform_create(ser)
                created.append(ser.instance.pk)
                # The single create's post-save scope check, per cable, so a
                # site-scoped user can't land one end outside their sites.
                self._assert_write_in_site_scope(
                    SimpleNamespace(data={"id": str(ser.instance.pk)}), "add"
                )
        order = {pk: i for i, pk in enumerate(created)}
        saved = sorted(self.queryset.filter(pk__in=created), key=lambda c: order[c.pk])
        return Response(
            {"created": len(saved),
             "results": self.get_serializer(saved, many=True).data},
            status=drf_status.HTTP_201_CREATED,
        )

    @extend_schema(parameters=[MAP_INCLUDE_PARAMETER])
    @action(detail=True, methods=["get"], url_path="trace")
    def trace(self, request, pk=None):
        from .trace import trace as run_trace, point_from_termination
        from .topology_views import device_scope_q, map_include, trace_device_graph
        cable = self.get_object()
        starts = [point_from_termination(t) for t in cable.terminations.all()]
        graph = run_trace(starts)
        return Response({
            "origin": {"type": "cable", "id": str(cable.id)},
            "device_graph": trace_device_graph(
                cable.tenant, graph,
                scope_q=device_scope_q(request.user, cable.tenant),
                include=map_include(request), request=request,
            ),
            **graph,
        })

    @action(detail=True, methods=["get"], url_path="strand")
    def strand(self, request, pk=None):
        """End-to-end path of one fibre strand: /api/cables/<id>/strand/?n=7."""
        from .topology_views import cable_strand_path

        try:
            n = int(request.query_params.get("n", "1"))
        except (TypeError, ValueError):
            return Response({"detail": "n must be an integer"}, status=400)
        cable = self.get_object()
        if n < 1 or (cable.fiber_count and n > cable.fiber_count):
            return Response({"detail": "strand out of range"}, status=400)
        return Response(cable_strand_path(cable, n))

    def _route_plan(self, request, plan_id):
        """The tenant's floor plan ``plan_id`` the reader may view - a view's
        source, since routes live on the source - or None."""
        from auth_api import rbac

        from . import floor_plan_snapshots as snaps
        from .models import FloorPlan

        tenant = _get_active_tenant(self.request)
        try:
            qs = FloorPlan.objects.filter(id=plan_id, tenant=tenant)
            plan = rbac.restrict_queryset(
                qs, request.user, tenant, "floorplan", "view"
            ).first()
        except (DjangoValidationError, ValueError, TypeError):
            return None
        if plan is not None and snaps.is_view(plan):
            plan = plan.source if plan.source_id else None
        return plan

    @action(detail=True, methods=["post"], url_path="auto-route")
    def auto_route(self, request, pk=None):
        """Compute the best tray route for this cable on a floor plan and
        store it (``api/cable_routing.py``): the cable's path on the plan, and
        the plan's trays on it replace the cable's trays *on that plan*
        (other plans' assignments are kept). The computed length fills
        ``length`` when it is blank or was computed before; ``overwrite:
        true`` replaces a length a person entered. Body: ``{"floor_plan":
        id, "overwrite"?}``."""
        from .cable_routing import NoRoute, PlanRouter, auto_route, path_data

        cable = self.get_object()
        plan = self._route_plan(request, (request.data or {}).get("floor_plan"))
        if plan is None:
            return Response({"detail": "Unknown floor plan."}, status=400)
        try:
            done = auto_route(plan, cable,
                              overwrite=bool((request.data or {}).get("overwrite")))
        except NoRoute as exc:
            if exc.unplaced:
                return Response({"detail": str(exc)}, status=400)
            return Response({"reachable": False, "detail": str(exc)})
        if done is None:
            # Both ends stand on one tile (a same-rack patch): no route is
            # needed. Leave the cable alone rather than write a bogus 0 m.
            c = PlanRouter(plan).ends(cable)["A"][0]["tile"]
            centre = [c.x + c.width / 2, c.y + c.height / 2]
            return Response({
                "reachable": True,
                "point_to_point": True,
                "points": [centre, centre],
                "tray_ids": [],
                "tray_names": [],
                "length_m": None,
                "length_set": False,
            })
        route = done["route"]
        return Response({
            "reachable": True,
            "points": route["legs"][0]["points"],
            "tray_ids": route["tray_order"],
            "tray_names": [t.name for t in done["trays"]],
            "length_m": route["length_mm"] / 1000,
            "length_set": done["length_set"],
            "path": path_data(done["path"]),
        })

    @action(detail=True, methods=["get", "put"], url_path="routing")
    def routing(self, request, pk=None):
        """Read or set how this cable is routed on one floor plan.

        GET ``?floor_plan=<id>`` → ``{mode, trays: [{id, name, level,
        elevation_mm}], available: [...]}`` - ``mode`` is ``"trays"`` when the
        cable is assigned any tray on that plan, else ``"point-to-point"``.

        PUT ``{floor_plan, tray_ids: [...]}`` replaces THIS plan's assignment
        in the given order (other plans' assignments are untouched). An empty
        list is point-to-point - a legitimate answer, not a no-op. When both
        ends are placed on the plan, the route through those trays (or the
        direct run) is stored as the cable's path there, in travel order;
        ``path`` answers it (null when there is none). The PUT also answers
        ``reachable``, like auto-route: false (with ``detail``) when the
        trays named do not connect the two ends - the assignment is kept,
        but no path is stored and any earlier one is removed; null when no
        route applies (an end not placed on the plan, or both on one tile).

        The auto-route action picks the trays for you; this is the manual
        twin, so an operator can see what a run follows and name the exact
        ducts it should take instead.
        """
        from auth_api import rbac

        from .cable_routing import PlanRouter, delete_path, path_data, save_path
        from .models import FloorPlanCablePath

        cable = self.get_object()
        tenant = _get_active_tenant(self.request)
        plan_id = (
            request.query_params.get("floor_plan")
            if request.method == "GET"
            else (request.data or {}).get("floor_plan")
        )
        plan = self._route_plan(request, plan_id)
        if plan is None:
            return Response({"detail": "Unknown floor plan."}, status=400)
        path = None
        extra = {}

        def shape(trays):
            return [
                {
                    "id": str(t.id),
                    "name": t.name,
                    "level": t.level,
                    "elevation_mm": t.elevation_mm,
                }
                for t in trays
            ]

        if request.method == "PUT":
            if not rbac.can_act_on(
                request.user, tenant, "cable", "change", cable
            ):
                raise PermissionDenied("You may not re-route this cable.")
            ids = (request.data or {}).get("tray_ids") or []
            if not isinstance(ids, list):
                return Response({"tray_ids": "Expected a list."}, status=400)
            # Only trays on THIS plan (which is already tenant-scoped) may be
            # named - an id from another plan or tenant is simply not found.
            by_id = {str(t.id): t for t in plan.trays.all()}
            unknown = [str(i) for i in ids if str(i) not in by_id]
            if unknown:
                return Response(
                    {"tray_ids": f"Not a tray on this plan: {unknown[0]}"},
                    status=400,
                )
            chosen = list({str(t.id): t for t in (by_id[str(i)] for i in ids)}.values())
            with transaction.atomic():
                cable.trays.remove(*cable.trays.filter(floor_plan=plan))
                if chosen:
                    cable.trays.add(*chosen)
                route = PlanRouter(plan).route(cable, tray_ids=[t.id for t in chosen])
                if route is not None and (route["reachable"] or not chosen):
                    route["tray_order"] = [str(t.id) for t in chosen]
                    path = save_path(plan, cable, route, sync_trays=False)
                    extra["reachable"] = True
                else:
                    delete_path(plan, cable)
                    if route is None:
                        extra["reachable"] = None
                        if chosen:
                            extra["detail"] = (
                                "Trays assigned. No route is stored: both ends must be "
                                "placed on this plan, on different tiles."
                            )
                    else:
                        extra["reachable"] = False
                        extra["detail"] = (
                            "Trays assigned, but they do not connect the two ends, so no "
                            "route is stored. Add the missing tray or pick trays that "
                            "join both ends."
                        )
        else:
            path = FloorPlanCablePath.objects.filter(floor_plan=plan, cable=cable).first()
            chosen = [t for t in cable.trays.all() if t.floor_plan_id == plan.id]
            if path is not None:
                # The stored travel order, then any other assigned tray.
                rank = {tid: i for i, tid in enumerate(path.tray_order or [])}
                chosen.sort(key=lambda t: (rank.get(str(t.id), len(rank)), t.name))

        return Response({
            "mode": "trays" if chosen else "point-to-point",
            "trays": shape(chosen),
            "available": shape(plan.trays.all()),
            "path": path_data(path) if path is not None else None,
            **extra,
        })

    @action(detail=True, methods=["get"], url_path="floor-plan")
    def floor_plan(self, request, pk=None):
        """The floor plan where this cable can be traced - a plan whose trays
        carry it, else one that tiles either of its devices (or their racks).
        `{plan_id: <id|null>}` - powers the "trace on map" button."""
        from .models import FloorPlan, FloorPlanTile

        cable = self.get_object()
        # 1) A plan that routes this cable through a tray.
        tray = cable.trays.select_related("floor_plan").first()
        if tray is not None:
            return Response({"plan_id": str(tray.floor_plan_id)})
        # 2) A plan that tiles either end's device, or that device's rack.
        device_ids, rack_ids = set(), set()
        for term in cable.terminations.all():
            point = term.point
            dev_id = getattr(point, "device_id", None)
            if dev_id is None:
                continue
            device_ids.add(dev_id)
        if device_ids:
            for rid in Device.objects.filter(id__in=device_ids).values_list(
                "rack_id", flat=True
            ):
                if rid:
                    rack_ids.add(rid)
        tile = (
            FloorPlanTile.objects.filter(floor_plan__tenant=cable.tenant)
            .filter(Q(device_id__in=device_ids) | Q(rack_id__in=rack_ids))
            .select_related("floor_plan")
            .first()
        )
        return Response(
            {"plan_id": str(tile.floor_plan_id) if tile is not None else None}
        )


class _DevicePortViewSet(NameRangeCreateMixin, ComponentBulkMixin, TenantScopedViewSet):
    """Shared base for FrontPort / RearPort - no direct tenant FK; scope via
    device.tenant, like interfaces."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}

    pagination_class = StandardPagination
    tenant_field = None
    bulk_str_fields = ("type", "description")
    bulk_tags = True
    bulk_name_scope_field = "device_id"
    # More text fields ``search`` matches besides the name and the device's.
    search_extra: tuple[str, ...] = ()

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(device__tenant=tenant)
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                hit = Q(name__icontains=s) | Q(device__name__icontains=s)
                for f in self.search_extra:
                    hit |= Q(**{f"{f}__icontains": s})
                qs = qs.filter(hit) | qs.filter(cf_text_q(qs.model, s))
            device_id = self.request.query_params.get("device")
            if device_id:
                qs = qs.filter(device_id=device_id)
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        device = serializer.validated_data.get("device") or (
            serializer.instance.device if serializer.instance else None
        )
        if device is None or device.tenant_id != tenant.id:
            raise ValidationError({"device_id": "Pick a device in the current tenant."})
        name = serializer.validated_data.get("name") or (
            serializer.instance.name if serializer.instance else ""
        )
        model = self.queryset.model
        clash = model.objects.filter(device=device, name=name)
        if serializer.instance is not None:
            clash = clash.exclude(pk=serializer.instance.pk)
        if clash.exists():
            raise ValidationError({"name": "This device already has a port with that name."})

    def _create_one(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()


@extend_schema_view(
    list=extend_schema(
        summary="Read the tenant's fibre color palette (singleton)",
        responses=FiberSettingsSerializer,
        tags=["fiber"],
    ),
    create=extend_schema(
        summary="Save an edited fibre color palette",
        request=FiberSettingsSerializer,
        responses=FiberSettingsSerializer,
        tags=["fiber"],
    ),
)
class FiberSettingsViewSet(viewsets.ViewSet):
    """The tenant's fibre color palette - a singleton. GET reads it (creating
    the TIA-598-C default on first access); POST saves an edited palette."""

    permission_classes = [permissions.IsAuthenticated]

    def _obj(self):
        return FiberSettings.for_tenant(_get_active_tenant(self.request))

    def list(self, request):
        return Response(FiberSettingsSerializer(self._obj()).data)

    def create(self, request):
        # The palette colours every cable in the tenant, so saving it needs
        # change on cables tenant-wide: a site-limited grant does not reach
        # it (#552).
        from auth_api import rbac

        tenant = _get_active_tenant(request)
        if not rbac.has_unscoped_action(request.user, tenant, "cable", "change"):
            raise PermissionDenied("Changing the fibre palette needs change on cables.")
        ser = FiberSettingsSerializer(
            FiberSettings.for_tenant(tenant), data=request.data, partial=True
        )
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)


class RearPortViewSet(_DevicePortViewSet):
    queryset = (
        RearPort.objects.select_related("device")
        .prefetch_related(TAGS, "terminations__cable__status", "reservations", "front_ports")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = RearPortSerializer
    bulk_int_fields = ("positions",)
    bulk_bool_fields = ("mark_connected",)

    def check_bulk_rows(self, rows, updates):
        # The single-edit rules hold for bulk edit too (#334): no rear port
        # drops a position a front port maps onto, and a splitter keeps one.
        from .serializers import _refuse_unmapping

        if "positions" not in updates:
            return
        positions = updates["positions"]
        if positions is None or positions < 1:
            raise ValidationError({"positions": "Must be at least 1."})
        for row in rows:
            if row.is_splitter and positions != 1:
                raise ValidationError(
                    {"positions": f"{row.name} is a splitter - it has exactly "
                     "1 input position."}
                )
            try:
                _refuse_unmapping(row.front_ports.all(), positions)
            except ValidationError as e:
                raise ValidationError(
                    {"positions": f"{row.device.name} {row.name}: "
                     f"{e.detail['positions'][0]}"}
                ) from None


class FrontPortViewSet(_DevicePortViewSet):
    queryset = (
        # The rear port's device too: the serializer names it, and without
        # it a patch panel's Front ports tab ran a query per port (#444).
        FrontPort.objects.select_related("device", "rear_port", "rear_port__device")
        .prefetch_related(TAGS, "terminations__cable__status", "reservations")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = FrontPortSerializer
    bulk_bool_fields = ("mark_connected",)

    def _range_row(self, data, base, i) -> None:
        # "FP[1-12]" at position 1 is twelve ports on positions 1-12, not
        # twelve on position 1 (#334). Splitter outputs all share position 1.
        # Each row is checked on its own.
        from .serializers import check_front_port_mapping

        width = base.get("positions") or 1
        rear = data.get("rear_port")
        step = 0 if rear is not None and rear.is_splitter else i * width
        data["rear_port_position"] = (base.get("rear_port_position") or 1) + step
        check_front_port_mapping(
            data.get("device"), data.get("rear_port"),
            data["rear_port_position"], width,
        )


class ConsolePortViewSet(_DevicePortViewSet):
    queryset = (
        ConsolePort.objects.select_related("device")
        .prefetch_related(TAGS, "terminations__cable__status", "reservations")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = ConsolePortSerializer


class AuxPortViewSet(_DevicePortViewSet):
    queryset = (
        AuxPort.objects.select_related("device")
        .prefetch_related(TAGS, "terminations__cable__status", "reservations")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = AuxPortSerializer


class AntennaViewSet(_DevicePortViewSet):
    """Radiating elements (#111). Rides the device-port base for its tenant
    scoping and ?device= filter; there is nothing to cable here."""

    queryset = (
        Antenna.objects.select_related("device")
        .prefetch_related(TAGS)
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = AntennaSerializer
    bulk_str_fields = ("antenna_type", "polarization", "connector",
                       "description")


class ConsoleServerPortViewSet(_DevicePortViewSet):
    queryset = (
        ConsoleServerPort.objects.select_related("device")
        .prefetch_related(TAGS, "terminations__cable__status", "reservations")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = ConsoleServerPortSerializer
    bulk_int_fields = ("speed",)


class PowerPortViewSet(_DevicePortViewSet):
    queryset = (
        PowerPort.objects.select_related("device")
        .prefetch_related(TAGS, "terminations__cable__status", "reservations", "outlets")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = PowerPortSerializer


class PowerOutletViewSet(_DevicePortViewSet):
    queryset = (
        PowerOutlet.objects.select_related("device", "power_port")
        .prefetch_related(TAGS, "terminations__cable__status", "reservations")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = PowerOutletSerializer
    bulk_str_fields = ("type", "description", "feed_leg")

    def _check(self, serializer):
        super()._check(serializer)
        # The feeding inlet must live on the same device as the outlet.
        port = serializer.validated_data.get("power_port") or (
            serializer.instance.power_port if serializer.instance else None
        )
        device = serializer.validated_data.get("device") or (
            serializer.instance.device if serializer.instance else None
        )
        if port is not None and device is not None and port.device_id != device.id:
            raise ValidationError(
                {"power_port_id": "Pick an inlet on the same device."}
            )



class _CoolingComponentViewSet(_DevicePortViewSet):
    """Cooling intakes and outflows (#434): device components, scoped and
    filtered like power ports and outlets. ``?picker=1`` returns id, name
    and device."""

    bulk_str_fields = ("label", "connector", "description")
    bulk_int_fields = ("diameter_mm",)
    #: ?param → the field it filters on.
    cooling_filters: dict = {}

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return CoolingComponentMiniSerializer
        return self.serializer_class

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            p = self.request.query_params
            for param, field in self.cooling_filters.items():
                val = p.get(param)
                if val:
                    qs = qs.filter(**{field: val})
            # Pickers leave out the device being edited (an intake's outflow
            # sits on another device).
            other = p.get("exclude_device")
            if other:
                qs = qs.exclude(device_id=other)
        return qs


class CoolingIntakeViewSet(_CoolingComponentViewSet):
    queryset = (
        CoolingIntake.objects
        .select_related("device", "cooling_feed__source", "outflow__device")
        .prefetch_related(TAGS)
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = CoolingIntakeSerializer
    cooling_filters = {"cooling_feed": "cooling_feed_id", "outflow": "outflow_id"}


class CoolingOutflowViewSet(_CoolingComponentViewSet):
    queryset = (
        CoolingOutflow.objects
        .select_related("device", "intake")
        .prefetch_related(TAGS, "intakes__device")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = CoolingOutflowSerializer
    cooling_filters = {"intake": "intake_id"}


# ─── Device-type component templates ─────────────────────────────────────────
class _ComponentTemplateViewSet(NameRangeCreateMixin, ComponentBulkMixin, TenantScopedViewSet):
    """Shared base for the per-device-type component templates - no direct
    tenant FK; scope via device_type.tenant. Filter with ?device_type=."""

    pagination_class = StandardPagination
    tenant_field = None
    bulk_str_fields = ("description",)
    bulk_name_scope_field = "device_type_id"

    def _after_bulk_rename(self, renames) -> None:
        # The bulk path writes names straight to the table, so the rename
        # never reaches the template's save() hook. Follow it into the type's
        # photo markers / faceplate slots and the child components' marker
        # keys the same way a single rename does, or the placed ports orphan
        # and sync keeps expecting the old names.
        kind = _TEMPLATE_MARKER_KIND.get(self.queryset.model.__name__)
        if not kind:
            return
        types: dict = {}
        for row, old, new in renames:
            dt = types.setdefault(row.device_type_id, row.device_type)
            rename_marker_refs(dt, kind, old, new)

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(device_type__tenant=tenant)
        if self.request:
            dt = self.request.query_params.get("device_type")
            if dt:
                qs = qs.filter(device_type_id=dt)
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        dt = serializer.validated_data.get("device_type") or (
            serializer.instance.device_type if serializer.instance else None
        )
        if dt is None or dt.tenant_id != tenant.id:
            raise ValidationError(
                {"device_type_id": "Pick a device type in the current tenant."}
            )
        name = serializer.validated_data.get("name") or (
            serializer.instance.name if serializer.instance else ""
        )
        model = self.queryset.model
        clash = model.objects.filter(device_type=dt, name=name)
        if serializer.instance is not None:
            clash = clash.exclude(pk=serializer.instance.pk)
        if clash.exists():
            raise ValidationError(
                {"name": "This device type already has a template with that name."}
            )

    def _create_one(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()


class InterfaceTemplateViewSet(_ComponentTemplateViewSet):
    queryset = InterfaceTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = InterfaceTemplateSerializer
    bulk_str_fields = ("type", "description")
    bulk_bool_fields = ("enabled", "mgmt_only")


class DeviceTypeServiceViewSet(_ComponentTemplateViewSet):
    """Service templates on a device type - materialise onto new devices as
    Services (see ``materialize_device_components``)."""

    queryset = DeviceTypeService.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = DeviceTypeServiceSerializer


class ConsolePortTemplateViewSet(_ComponentTemplateViewSet):
    queryset = ConsolePortTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = ConsolePortTemplateSerializer


class AuxPortTemplateViewSet(_ComponentTemplateViewSet):
    queryset = AuxPortTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = AuxPortTemplateSerializer


class AntennaTemplateViewSet(_ComponentTemplateViewSet):
    queryset = AntennaTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = AntennaTemplateSerializer


class InventoryItemTemplateViewSet(_ComponentTemplateViewSet):
    queryset = (
        InventoryItemTemplate.objects
        .select_related("device_type", "manufacturer").order_by(NATURAL_NAME)
    )
    serializer_class = InventoryItemTemplateSerializer


class InventoryItemViewSet(InventoryMoveMixin, _DevicePortViewSet):
    queryset = (
        InventoryItem.objects
        .select_related("device", "device__site", "manufacturer", "parent", "interface",
                        "accessory_type", "status", "site", "location", "module_type")
        .prefetch_related(TAGS)
        .order_by(natural("device__name"), natural("site__name"), NATURAL_NAME)
    )
    # Moving a part (docs/dcim/stock.md) changes it; installing a module
    # from stock changes the item and needs add on modules where it lands.
    rbac_action_map = {**_DevicePortViewSet.rbac_action_map,
                       "move": "change", "install_module": "change"}
    serializer_class = InventoryItemSerializer
    # InventoryItem has no `type` column - its own allowlist. kind/media are
    # choice-backed CharFields (validated against the model choices); status
    # is the tenant's Status catalog; capacity is raw bytes. The port is set
    # one item at a time (it is unique per interface).
    bulk_str_fields = (
        "description", "part_id", "serial_number", "asset_tag",
        "kind", "media", "speed", "standard", "connector", "order_ref",
    )
    bulk_date_fields = ("expected_on",)
    bulk_int_fields = ("capacity_bytes", "wavelength_nm", "reach_m")
    bulk_fk_fields = {"status_id": Status}

    # ``picker=1`` from the transceiver picker: the full row is light enough.
    extra_query_params = ("picker",)
    search_extra = ("serial_number", "part_id", "asset_tag", "order_ref")

    def get_queryset(self):
        # ``kind=transceiver`` and ``in_port=false``: the set-transceiver
        # dialog's free optics on one device.
        # The Transceivers list (docs/dcim/inventory.md → Transceivers list)
        # adds ``site``, ``part``, ``standard`` and ``cabled``. The stock
        # pool (docs/dcim/stock.md) adds ``home``, ``location``, ``status``,
        # ``fits`` and ``near_site``.
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        # A part on a device is its device's tenant's; one in stock its
        # site's.
        qs = self.queryset.filter(Q(device__tenant=tenant)
                                  | Q(device__isnull=True, site__tenant=tenant))
        if not self.request:
            return restrict_for_view(self, qs)
        p = self.request.query_params
        s = p.get("search", "").strip()
        if s:
            hit = Q(name__icontains=s) | Q(device__name__icontains=s)
            for f in self.search_extra:
                hit |= Q(**{f"{f}__icontains": s})
            qs = qs.filter(hit) | qs.filter(cf_text_q(qs.model, s))
        if device_id := p.get("device"):
            qs = qs.filter(device_id=device_id)
        qs = restrict_for_view(self, qs)
        if kind := p.get("kind"):
            qs = qs.filter(kind=kind)
        in_port = p.get("in_port")
        if in_port in ("true", "false"):
            qs = qs.filter(interface__isnull=in_port == "false")
        if site := p.get("site"):
            qs = qs.filter(Q(device__site_id=site) | Q(device__isnull=True, site_id=site))
        qs = self._stock_filters(qs, p)
        if part := p.get("part", "").strip():
            qs = qs.filter(part_id__icontains=part)
        if standard := p.get("standard", "").strip():
            qs = qs.filter(standard__iexact=standard)
        from django.db.models import BooleanField, Exists, ExpressionWrapper

        cabled = Q(Exists(CableTermination.objects.filter(interface=OuterRef("interface_id"))))
        cabled |= Q(interface__mark_connected=True)
        qs = qs.annotate(_iface_cabled=ExpressionWrapper(cabled, output_field=BooleanField()))
        if p.get("cabled") in ("true", "false"):
            qs = qs.filter(_iface_cabled=p.get("cabled") == "true")
        return qs

    def _stock_filters(self, qs, p):
        from .stock_filters import stock_filters

        return stock_filters(qs, p, _get_active_tenant(self.request))

    def _check(self, serializer):
        # A part in stock has no device to check; its site is the tenant's
        # (the serializer's scoped field) and names repeat freely there.
        device = serializer.validated_data.get("device", (
            serializer.instance.device if serializer.instance else None))
        if device is None:
            self._tenant_or_403()
            return
        super()._check(serializer)

    def perform_update(self, serializer):
        before = (serializer.instance.device_id, serializer.instance.site_id,
                  serializer.instance.location_id)
        super().perform_update(serializer)
        item = serializer.instance
        if (item.device_id, item.site_id, item.location_id) != before:
            from .stock import _follow

            _follow(item)

    def check_bulk_rows(self, rows, updates):
        # Only a transceiver sits in a port, in bulk as one by one.
        if "kind" in updates and updates["kind"] != "transceiver":
            seated = [r.name for r in rows if r.interface_id]
            if seated:
                raise ValidationError(
                    {"kind": "Only a transceiver sits in a port. Remove these from "
                     f"their ports first: {', '.join(sorted(seated)[:5])}."}
                )


class DeviceBayTemplateViewSet(_ComponentTemplateViewSet):
    queryset = DeviceBayTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = DeviceBayTemplateSerializer


class DeviceBayViewSet(_DevicePortViewSet):
    # Bays have no `type` field - the shared port base declares one for
    # front/rear ports, and bulk-updating `type` here used to 500 inside
    # the choices lookup instead of returning a 400.
    bulk_str_fields = ("description",)
    queryset = (
        DeviceBay.objects.select_related("device", "installed_device")
        .prefetch_related(TAGS)
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = DeviceBaySerializer


class ModuleBayTemplateViewSet(_ComponentTemplateViewSet):
    queryset = ModuleBayTemplate.objects.select_related(
        "device_type", "default_module_type"
    ).order_by(NATURAL_NAME)
    serializer_class = ModuleBayTemplateSerializer


class TopologyViewViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    queryset = TopologyView.objects.all().order_by(NATURAL_NAME)
    serializer_class = TopologyViewSerializer
    pagination_class = StandardPagination
    # Reading the tenant's default takes view on topology views, like the
    # views themselves; who may set it is decided in the action.
    rbac_action_map = {"default": "view", "bulk_delete": "delete"}

    def _picker(self) -> bool:
        """``?picker=1`` on the list: names only, never the (large) state."""
        return (
            self.action == "list" and self.request is not None
            and self.request.query_params.get("picker") == "1"
        )

    def _summary(self) -> bool:
        """``?summary=1`` on the list: the Topology page's list of views -
        without the state, with who made and last changed each (from the
        change log) and whether it is the tenant's default."""
        return (
            self.action == "list" and self.request is not None
            and self.request.query_params.get("summary") == "1"
        )

    def get_serializer_class(self):
        if self._summary():
            return TopologyViewListSerializer
        if self._picker():
            return TopologyViewSummarySerializer
        return TopologyViewSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self._summary():
            from core.models import TenantSettings

            tenant = self._tenant_or_403()
            want = (
                TenantSettings.objects.filter(tenant=tenant)
                .values_list("default_topology_view", flat=True).first()
            )
            ctx["default_view"] = str(want) if want else None
        return ctx

    def get_queryset(self):
        qs = super().get_queryset()
        if self._summary():
            from django.db.models import CharField, OuterRef, Subquery
            from django.db.models.functions import Cast

            from audit.models import ChangeLogEntry

            log = ChangeLogEntry.objects.filter(
                object_type="api.topologyview",
                object_id=Cast(OuterRef("pk"), CharField()),
            )
            return qs.defer("state").annotate(
                created_by_name=Subquery(
                    log.filter(action="create").order_by("timestamp").values("user_name")[:1]
                ),
                updated_by_name=Subquery(
                    log.exclude(action="delete").order_by("-timestamp").values("user_name")[:1]
                ),
            )
        return qs.defer("state") if self._picker() else qs

    def perform_create(self, serializer):
        serializer.save(tenant=self._tenant_or_403())

    @extend_schema(
        methods=["GET"],
        summary="The saved view a bare /topology opens in this tenant",
        request=None,
        responses=TopologyDefaultViewSerializer,
    )
    @extend_schema(
        methods=["PUT"],
        summary="Set or clear the tenant's default topology view",
        request=TopologyDefaultViewSerializer,
        responses=TopologyDefaultViewSerializer,
    )
    @action(detail=False, methods=["get", "put"])
    def default(self, request):
        """The view a bare ``/topology`` opens for everyone in the tenant;
        ``{"id": null}`` is No view, and so is a default the caller can't
        see. Tenant admins set it, and anyone granted ``set_default`` - on
        the views that grant's row limits allow."""
        from auth_api import rbac
        from auth_api.permissions import can_manage_admin
        from core.models import TenantSettings

        tenant = self._tenant_or_403()
        views = self.get_queryset()
        if request.method == "GET":
            want = (
                TenantSettings.objects.filter(tenant=tenant)
                .values_list("default_topology_view", flat=True).first()
            )
            seen = views.filter(pk=want).exists() if want else False
            return Response({"id": str(want) if seen else None})

        user = request.user
        admin = can_manage_admin(user, tenant)
        if not admin and not rbac.has_action(user, tenant, "topologyview", "set_default"):
            raise PermissionDenied("Setting the default view needs set_default on topology views.")
        body = TopologyDefaultViewSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        want = body.validated_data["id"]
        view = None
        if want is not None:
            if not admin:
                views = rbac.restrict_queryset(
                    views, user, tenant, "topologyview", "set_default")
            view = views.defer("state").filter(pk=want).first()
            if view is None:
                raise ValidationError({"id": "No such view."})
        row = TenantSettings.for_tenant(tenant)
        if row.default_topology_view_id != (view.pk if view else None):
            row.default_topology_view = view
            row.save(update_fields=["default_topology_view", "updated_at"])
        return Response({"id": str(view.pk) if view else None})


class ModuleTypeViewSet(ModuleTypeCopyMixin, CatalogLocalityMixin, TenantScopedViewSet):
    """Module types - local or global under enhanced site separation, as
    device types are (#559, CatalogLocalityMixin)."""

    queryset = (
        ModuleType.objects.select_related("manufacturer")
        .prefetch_related(TAGS).order_by(NATURAL_NAME)
    )
    serializer_class = ModuleTypeSerializer
    pagination_class = StandardPagination
    rbac_action_map = dict(COPY_RBAC_ACTIONS)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return ModuleTypeMiniSerializer
        return ModuleTypeSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = (qs.filter(name__icontains=s)
                      | qs.filter(part_number__icontains=s)) | qs.filter(cf_text_q(qs.model, s))
            mfr = self.request.query_params.get("manufacturer")
            if mfr:
                qs = qs.filter(manufacturer_id=mfr)
        if self.get_serializer_class() is ModuleTypeSerializer:
            qs = qs.annotate(
                interface_template_count_annotated=_visible_n(self, "interface_templates"),
                module_count_annotated=_visible_n(self, "modules"),
            )
        return restrict_for_view(self, qs)

    @extend_schema(
        request={"multipart/form-data": {"type": "object", "properties": {
            "file": {"type": "string", "format": "binary"},
            "fit": {"type": "string"}, "up": {"type": "string"},
            "front": {"type": "string"},
        }}},
        responses={200: OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get", "post", "delete"], url_path="model",
            parser_classes=[MultiPartParser, FormParser])
    def model_file(self, request, pk=None):
        """The module type's 3D model (api.model_3d), drawn in every device
        it is installed in, posed at the bay's ``bay:`` anchor. GET downloads
        it; POST a multipart ``file`` sets or replaces it (the answer carries
        the anchor scan, ``model_scan``); DELETE removes it. Reading needs
        view on the module type, writing change."""
        from . import model_3d

        mt = self.get_object()
        out = model_3d.handle(request, mt, slugify(mt.name) or "module")
        return model_3d.respond(
            out, ModuleTypeSerializer(mt, context=self.get_serializer_context()).data
        )

    @extend_schema(
        request={"multipart/form-data": {"type": "object", "properties": {
            "file": {"type": "string", "format": "binary"},
        }}},
        responses={200: OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["get", "post", "delete"], url_path="model-far",
            parser_classes=[MultiPartParser, FormParser])
    def model_far_file(self, request, pk=None):
        """The module type's far-distance 3D model, beside its full one."""
        from . import model_3d

        mt = self.get_object()
        out = model_3d.handle(request, mt, slugify(mt.name) or "module", far=True)
        return model_3d.respond(
            out, ModuleTypeSerializer(mt, context=self.get_serializer_context()).data
        )

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="model-generated")
    def model_generated(self, request, pk=None):
        """The 3D model Danbyte generates for a module type without one
        (#544, api.model_generated); ``slot=w,h,d`` (mm, from the host's
        layout) sizes it to fill a generated chassis' bay. 404 when the
        module type has a model."""
        from django.http import Http404

        from . import model_generated

        mt = self.get_object()
        if mt.model_3d:
            raise Http404("The module type has its own model.")
        slot = model_generated.parse_slot(request.query_params.get("slot"))
        return model_generated.respond(request, mt, slot)


class ModuleInterfaceTemplateViewSet(NameRangeCreateMixin, TenantScopedViewSet):
    """Interface templates on a MODULE type - scope via module_type.tenant;
    filter with ?module_type=. A ``[a-b]`` range in the name fans out like it
    does for device-type templates, so ``{module}[1-24]`` is 24 rows (#147)."""

    queryset = ModuleInterfaceTemplate.objects.select_related("module_type").order_by(NATURAL_NAME)
    serializer_class = ModuleInterfaceTemplateSerializer
    pagination_class = StandardPagination
    tenant_field = None
    bulk_name_scope_field = "module_type_id"

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(module_type__tenant=tenant)
        if self.request:
            mt = self.request.query_params.get("module_type")
            if mt:
                qs = qs.filter(module_type_id=mt)
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        mt = serializer.validated_data.get("module_type") or (
            serializer.instance.module_type if serializer.instance else None
        )
        if mt is None or mt.tenant_id != tenant.id:
            raise ValidationError(
                {"module_type_id": "Pick a module type in the current tenant."}
            )

    def _create_one(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()


class ModulePowerPortTemplateViewSet(ModuleInterfaceTemplateViewSet):
    """Power port templates on a MODULE type (a PSU's inlet) - scoped and
    range-expanded exactly as its interface templates; ?module_type=."""

    queryset = (
        ModulePowerPortTemplate.objects.select_related("module_type").order_by(NATURAL_NAME)
    )
    serializer_class = ModulePowerPortTemplateSerializer


class ModuleRearPortTemplateViewSet(ModuleInterfaceTemplateViewSet):
    """Rear port templates on a MODULE type (a patch-panel insert's trunk
    side, #544) - scoped and range-expanded as its interface templates;
    ?module_type=."""

    queryset = (
        ModuleRearPortTemplate.objects.select_related("module_type").order_by(NATURAL_NAME)
    )
    serializer_class = ModuleRearPortTemplateSerializer


class ModuleFrontPortTemplateViewSet(ModuleInterfaceTemplateViewSet):
    """Front port templates on a MODULE type, each on one of the type's own
    rear port templates (#544); ?module_type=. A ranged name fans out over
    consecutive rear positions, as device-type front port templates do."""

    queryset = (
        ModuleFrontPortTemplate.objects
        .select_related("module_type", "rear_port_template").order_by(NATURAL_NAME)
    )
    serializer_class = ModuleFrontPortTemplateSerializer

    def _range_row(self, data, base, i) -> None:
        from .serializers import check_front_port_template_mapping

        width = base.get("positions") or 1
        rear = data.get("rear_port_template")
        step = 0 if rear is not None and rear.is_splitter else i * width
        data["rear_port_position"] = (base.get("rear_port_position") or 1) + step
        check_front_port_template_mapping(rear, data["rear_port_position"], width)


class ModuleBayViewSet(_DevicePortViewSet):
    # Bays have no `type` field - the shared port base declares one for
    # front/rear ports, and bulk-updating `type` here used to 500 inside
    # the choices lookup instead of returning a 400.
    bulk_str_fields = ("description",)
    queryset = (
        ModuleBay.objects.select_related("device__device_type__manufacturer")
        .prefetch_related(TAGS, "module__module_type", "module__status")
        .order_by(natural("device__name"), NATURAL_NAME)
    )
    serializer_class = ModuleBaySerializer


class ModuleViewSet(ModuleRemoveMixin, TenantScopedViewSet):
    """Installed modules. Creating one stamps the module type's interfaces
    onto the host device, owned by the module; changing its type, bay or
    device re-stamps them; deleting it (or its bay) removes exactly those."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}

    queryset = (
        Module.objects.select_related(
            "device", "module_bay", "module_type", "status"
        ).prefetch_related(TAGS).order_by(natural("device__name"), natural("module_bay__name"))
    )
    serializer_class = ModuleSerializer
    pagination_class = StandardPagination
    tenant_field = None
    # Taking a module out (into stock or onto its device as a loose part)
    # removes its interfaces, as deleting it does (api.stock_views).
    rbac_action_map = {"remove": "delete"}

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(device__tenant=tenant)
        if self.request:
            device = self.request.query_params.get("device")
            if device:
                qs = qs.filter(device_id=device)
        return restrict_for_view(self, qs)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        device = serializer.validated_data.get("device")
        if device is None or device.tenant_id != tenant.id:
            raise ValidationError(
                {"device_id": "Pick a device in the current tenant."}
            )
        # create() runs in a transaction: a refused install rolls the module
        # row back with it.
        self._created_module = serializer.save()
        # Stamp the module's interfaces and power ports onto the host device;
        # with adopt_components, take over same-named components it has.
        adopt = self._flag("adopt_components")
        if adopt:
            align_ports(serializer.instance)  # Te1/1/1 is TenGigabitEthernet1/1/1
        self._install_report = self._install(
            lambda m: install_module_report(m, adopt=adopt), serializer.instance
        )

    def _flag(self, name) -> bool:
        return self.request.data.get(name) in (True, "true", "1", 1)

    @staticmethod
    def _suggestion_warnings(module) -> list[str]:
        """A module type outside its bay's suggestions is installed, with a
        note to say so (api.module_suggestions) - never refused."""
        from .module_suggestions import install_warning

        note = install_warning(module.module_bay, module.module_type)
        return [note] if note else []

    @staticmethod
    def _install(fn, module):
        try:
            return fn(module)
        except ModuleInstallConflict as exc:
            covered = isinstance(exc, ModuleBayCovered)
            detail = {"module_bay_id" if covered else "module_type_id": str(exc)}
            # What an install with adopt_components would take over - the
            # dialog offers the option when this is present.
            if exc.adoptable:
                detail["adoptable"] = exc.adoptable
            raise ValidationError(detail) from exc

    def create(self, request, *args, **kwargs):
        self._install_report = None
        resp = super().create(request, *args, **kwargs)
        rep = self._install_report
        if resp.status_code == 201 and rep is not None:
            resp.data["created_interfaces"] = rep["created"]["interfaces"]
            resp.data["created_power_ports"] = rep["created"]["power_ports"]
            resp.data["created_rear_ports"] = rep["created"]["rear_ports"]
            resp.data["created_front_ports"] = rep["created"]["front_ports"]
            resp.data["adopted"] = rep["adopted"]
            module = getattr(self, "_created_module", None)
            if module is not None:
                resp.data["warnings"] = self._suggestion_warnings(module)
        return resp

    def perform_update(self, serializer):
        tenant = self._tenant_or_403()
        device = serializer.validated_data.get("device")
        if device is not None and device.tenant_id != tenant.id:
            raise ValidationError(
                {"device_id": "Pick a device in the current tenant."}
            )
        before = Module.objects.values(
            "module_type_id", "module_bay_id", "device_id"
        ).get(pk=serializer.instance.pk)
        module = serializer.save()
        # A new type, bay or device changes which interfaces the module
        # contributes: keep and rename the ones that still correspond,
        # remove only those the new type lacks, create the rest (#366).
        # update() runs in a transaction, so a refusal rolls back.
        if (
            module.module_type_id != before["module_type_id"]
            or module.module_bay_id != before["module_bay_id"]
            or module.device_id != before["device_id"]
        ):
            confirm = self._flag("confirm_remove")
            adopt = self._flag("adopt_components")
            try:
                self._interface_report = self._install(
                    lambda m: reinstall_module(
                        m, before, confirm_remove=confirm, adopt=adopt),
                    module,
                )
            except ModuleRemovalUnconfirmed as exc:
                raise ValidationError({"confirm_remove": str(exc)}) from exc
        if (module.module_type_id != before["module_type_id"]
                or module.module_bay_id != before["module_bay_id"]):
            self._warnings = self._suggestion_warnings(module)

    def update(self, request, *args, **kwargs):
        self._interface_report = None
        self._warnings = None
        resp = super().update(request, *args, **kwargs)
        if resp.status_code == 200 and self._interface_report is not None:
            resp.data["interfaces"] = self._interface_report
        if resp.status_code == 200 and self._warnings is not None:
            resp.data["warnings"] = self._warnings
        return resp

    def perform_destroy(self, instance):
        # Interface.module and PowerPort.module cascade: the module's own
        # components go with it, whichever path deletes it (this, its bay,
        # its device).
        uninstall_module(instance)
        instance.delete()


class ConsoleServerPortTemplateViewSet(_ComponentTemplateViewSet):
    queryset = ConsoleServerPortTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = ConsoleServerPortTemplateSerializer


class PowerPortTemplateViewSet(_ComponentTemplateViewSet):
    queryset = PowerPortTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = PowerPortTemplateSerializer


class PowerOutletTemplateViewSet(_ComponentTemplateViewSet):
    queryset = (
        PowerOutletTemplate.objects
        .select_related("device_type", "power_port_template").order_by(NATURAL_NAME)
    )
    serializer_class = PowerOutletTemplateSerializer



class CoolingIntakeTemplateViewSet(_ComponentTemplateViewSet):
    queryset = CoolingIntakeTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = CoolingIntakeTemplateSerializer
    bulk_str_fields = ("connector", "description")
    bulk_int_fields = ("diameter_mm",)


class CoolingOutflowTemplateViewSet(_ComponentTemplateViewSet):
    queryset = (
        CoolingOutflowTemplate.objects
        .select_related("device_type", "intake_template").order_by(NATURAL_NAME)
    )
    serializer_class = CoolingOutflowTemplateSerializer
    bulk_str_fields = ("connector", "description")
    bulk_int_fields = ("diameter_mm",)


class RearPortTemplateViewSet(_ComponentTemplateViewSet):
    queryset = RearPortTemplate.objects.select_related("device_type").order_by(NATURAL_NAME)
    serializer_class = RearPortTemplateSerializer


class FrontPortTemplateViewSet(_ComponentTemplateViewSet):
    queryset = (
        FrontPortTemplate.objects
        .select_related("device_type", "rear_port_template").order_by(NATURAL_NAME)
    )
    serializer_class = FrontPortTemplateSerializer

    def _range_row(self, data, base, i) -> None:
        # Same fan-out as device front ports (#334): consecutive positions.
        from .serializers import check_front_port_template_mapping

        width = base.get("positions") or 1
        rear = data.get("rear_port_template")
        step = 0 if rear is not None and rear.is_splitter else i * width
        data["rear_port_position"] = (base.get("rear_port_position") or 1) + step
        check_front_port_template_mapping(rear, data["rear_port_position"], width)


# ─── Virtualization ──────────────────────────────────────────────────────────
class _SlugCatalogViewSet(TenantScopedViewSet):
    """Shared create/update slug handling for the simple cluster catalogs."""

    pagination_class = StandardPagination
    model = None
    count_rel = None  # related_name to count for the *_count field

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(
                    description__icontains=s
                ) | qs.filter(cf_text_q(qs.model, s))
        return qs.annotate(
            cluster_count_annotated=_visible_n(self, self.count_rel)
        ).order_by(NATURAL_NAME)

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, self.model)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = getattr(obj, self.count_rel).count()
        if n:
            return Response(
                {"detail": f"{n} cluster{'s' if n != 1 else ''} use this - "
                           "reassign or delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class ClusterTypeViewSet(_SlugCatalogViewSet):
    queryset = ClusterType.objects.all().order_by(NATURAL_NAME)
    serializer_class = ClusterTypeSerializer
    model = ClusterType
    count_rel = "clusters"

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return ClusterTypeMiniSerializer
        return ClusterTypeSerializer


class ClusterGroupViewSet(_SlugCatalogViewSet):
    queryset = ClusterGroup.objects.all().order_by(NATURAL_NAME)
    serializer_class = ClusterGroupSerializer
    model = ClusterGroup
    count_rel = "clusters"

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return ClusterGroupMiniSerializer
        return ClusterGroupSerializer


class ClusterViewSet(TenantScopedViewSet):
    queryset = Cluster.objects.all().order_by(NATURAL_NAME)
    serializer_class = ClusterSerializer
    pagination_class = StandardPagination

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._fill_vm_sites(serializer.instance)

    def perform_update(self, serializer):
        super().perform_update(serializer)
        self._fill_vm_sites(serializer.instance)

    def _fill_vm_sites(self, cluster) -> None:
        """Ticking `apply_site_to_vms` (or changing the site while it is on)
        backfills the VMs that have no site of their own."""
        from .cluster_site import apply_cluster_site

        apply_cluster_site(cluster)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            from .serializers import ClusterMiniSerializer
            return ClusterMiniSerializer
        return ClusterSerializer

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("type", "group", "site", "status")
            .prefetch_related(TAGS)
            .annotate(vm_count_annotated=_visible_n(self, "virtual_machines"))
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(
                    description__icontains=s
                ) | qs.filter(cf_text_q(qs.model, s))
        if self.request:
            ctype = self.request.query_params.get("type")
            if ctype:
                qs = qs.filter(type_id=ctype)
            group = self.request.query_params.get("group")
            if group:
                qs = qs.filter(group_id=group)
        return restrict_for_view(self, qs)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.virtual_machines.count()
        if n:
            return Response(
                {"detail": f"{n} virtual machine{'s' if n != 1 else ''} run on "
                           "this cluster - reassign or delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    @extend_schema(
        parameters=[OpenApiParameter(
            "template", OpenApiTypes.UUID, required=True,
            description="An export template with object type cluster.",
        )],
        responses={200: OpenApiTypes.OBJECT},
    )
    @action(detail=True, methods=["get"])
    def render(self, request, pk=None):
        """``{output, template}``: a cluster export template rendered for this
        cluster - the same as ``/api/export-templates/<id>/render/?object=``.
        The caller needs view on the cluster and on export templates."""
        from jinja2 import TemplateError

        from auth_api import rbac

        from .export_templates import object_for, render_object_config

        cluster = self.get_object()
        tenant = self._tenant_or_403()
        user = request.user
        if not (user.is_superuser or rbac.has_action(user, tenant, "exporttemplate", "view")):
            raise PermissionDenied("You may not view export templates.")
        tid = request.query_params.get("template")
        try:
            tmpl = rbac.restrict_queryset(
                ExportTemplate.objects.filter(tenant=tenant, object_type="cluster"),
                user, tenant, "exporttemplate", "view",
            ).filter(pk=tid).first() if tid else None
        except (ValueError, DjangoValidationError):
            tmpl = None
        if tmpl is None:
            return Response({"detail": "Unknown cluster template."},
                            status=drf_status.HTTP_400_BAD_REQUEST)
        try:
            obj = object_for(tmpl, tenant, user, cluster.pk)
            if obj is None:
                raise NotFound("Unknown cluster.")
            output = render_object_config(tmpl, obj, tenant, user)
        except (ValueError, TemplateError) as exc:
            return Response({"detail": str(exc)}, status=drf_status.HTTP_400_BAD_REQUEST)
        return Response({"output": output, "template": tmpl.name})


class VirtualSwitchViewSet(BulkEditMixin, TenantScopedViewSet):
    queryset = VirtualSwitch.objects.all().order_by(NATURAL_NAME)
    serializer_class = VirtualSwitchSerializer
    pagination_class = StandardPagination
    # The VRF is what a switch's page edits; the rest comes from the sync.
    bulk_edit = BulkEditSpec(fields=("vrf_id",), tags=False)

    def get_queryset(self):
        qs = (
            super().get_queryset().select_related("cluster", "vrf")
            .prefetch_related(
                Prefetch("uplink_interfaces", queryset=Interface.objects.select_related("device"))
            )
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            cluster = self.request.query_params.get("cluster")
            if cluster:
                qs = qs.filter(cluster_id=cluster)
        return qs


class VirtualMachineGroupViewSet(TenantScopedViewSet):
    """vApps / resource pools / folders. Editable: the sync fills the name, but
    an operator may group a VM by hand and that grouping is never overwritten."""

    queryset = VirtualMachineGroup.objects.all().order_by(NATURAL_NAME)
    serializer_class = VirtualMachineGroupSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("cluster", "cluster__status", "cluster__site")
            .prefetch_related(TAGS)
        )
        if self.action == "list":
            qs = qs.annotate(vm_count_annotated=_visible_n(self, "virtual_machines"))
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(
                    description__icontains=s
                ) | qs.filter(cf_text_q(qs.model, s))
            cluster = self.request.query_params.get("cluster")
            if cluster:
                qs = qs.filter(cluster_id=cluster)
            kind = self.request.query_params.get("kind")
            if kind:
                qs = qs.filter(kind=kind)
            # A group has no site of its own; it is where its cluster is.
            site = self.request.query_params.get("site")
            if site:
                qs = qs.filter(cluster__site_id=site)
        return qs

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return VirtualMachineGroupMiniSerializer
        return VirtualMachineGroupSerializer


@extend_schema_view(list=extend_schema(
    parameters=[SOFTWARE_TARGET_PARAMETER, *SOFTWARE_VERSION_PARAMETERS]
))
class VirtualMachineViewSet(
    TableListMixin, PrtgCleanupDeleteMixin, BulkEditMixin, CloneableMixin, AddressActionsMixin,
    TenantScopedViewSet,
):
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}
    queryset = VirtualMachine.objects.select_related("status").order_by(NATURAL_NAME)
    serializer_class = VirtualMachineSerializer
    # Server paging, sorting, facets and the slim row (#482, #487).
    table_spec = list_specs.VM_TABLE
    # The list's bulk edit. Name, primary IP and sizing are per VM; the
    # hypervisor-owned fields stay with the sync.
    bulk_edit = BulkEditSpec(
        fields=(
            "status_id", "role_id", "platform_id", "cluster_id", "group_id",
            "device_id", "site_id", "description", "prtg_sync",
        ),
        custom_fields=True,
    )
    rbac_action_map = {
        **BulkEditMixin.rbac_action_map,
        **PrtgCleanupDeleteMixin.rbac_action_map,
        # Sending an intended VM to a runner is its own grant, not change.
        "provision": "provision",
    }

    def bulk_row_updates(self, rows, updates):
        """What a single save derives, per row: moving cluster drops a group
        on the old one (the serializer's rule), and a VM left without a site
        takes its cluster's when the cluster applies it (``_fill_site``)."""
        out: dict = {}
        cluster_id = updates.get("cluster_id")
        moved_to = Cluster.objects.filter(pk=cluster_id).first() if cluster_id else None
        for r in rows:
            extra = {}
            cluster = moved_to or r.cluster
            if (
                cluster_id and "group_id" not in updates and r.group_id
                and str(r.group.cluster_id) != str(cluster_id)
            ):
                extra["group_id"] = None
            site_id = updates["site_id"] if "site_id" in updates else r.site_id
            if (
                site_id is None and cluster is not None
                and cluster.apply_site_to_vms and cluster.site_id
            ):
                extra["site_id"] = cluster.site_id
            if extra:
                out[r.pk] = extra
        # Plan PRTG for the rows whose setting changed, once written.
        self._prtg_changed = [
            r.pk for r in rows
            if "prtg_sync" in updates and (r.prtg_sync or "inherit") != updates["prtg_sync"]
        ]
        return out

    def after_bulk_update(self, pks, updates):
        changed = getattr(self, "_prtg_changed", None) or []
        if not changed:
            return
        from prtg.provision import plan_after_save

        for vm in VirtualMachine.objects.select_related("tenant").filter(pk__in=changed):
            plan_after_save(vm)

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._fill_site(serializer.instance)
        _plan_prtg_on_save(serializer.instance, ("inherit", ""))

    def perform_update(self, serializer):
        old_prtg = _prtg_state(serializer.instance)
        super().perform_update(serializer)
        self._fill_site(serializer.instance)
        _plan_prtg_on_save(serializer.instance, old_prtg)

    def _fill_site(self, vm) -> None:
        from .cluster_site import apply_cluster_site

        apply_cluster_site(vm.cluster, only_vm=vm)
    pagination_class = StandardPagination
    # Name + primary IP are identity; carry placement + sizing.
    clone_fields = (
        "cluster", "role", "platform", "device", "site", "status",
        "vcpus", "memory_mb", "disk_gb", "description",
    )

    @action(detail=True, methods=["get"], url_path="spec-sheet")
    def spec_sheet(self, request, pk=None):
        """A printable PDF datasheet of this object (#150): header, stat boxes,
        details, components, interfaces, comments and images. Inline by
        default; ``?download=1`` forces a download."""
        from django.http import HttpResponse

        from .spec_sheets import render_spec_pdf, spec_filename

        obj = self.get_object()
        pdf = render_spec_pdf("vm", obj, request)
        disposition = "attachment" if request.query_params.get("download") else "inline"
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'{disposition}; filename="{spec_filename(obj)}"'
        return resp

    @action(detail=True, methods=["get"], url_path="config-context")
    def config_context(self, request, pk=None):
        from .config_context import render_config_context

        return Response(render_config_context(self.get_object()))

    @extend_schema(
        request=inline_serializer(
            name="VMProvisionRequest", fields={"target_id": serializers.UUIDField()},
        ),
        responses={202: OpenApiTypes.OBJECT},
    )
    @action(detail=True, methods=["post"])
    def provision(self, request, pk=None):
        """Send this intended VM to an automation runner to be built.
        Body: ``{"target_id": "<automation target id>"}``. Danbyte never calls
        a hypervisor's write API: the runner holds those credentials. Needs
        the ``provision`` grant on virtual machines; audited."""
        from integrations.dispatch import enqueue_deploy, target_covers
        from integrations.models import AutomationTarget

        vm = self.get_object()
        if not vm.intended:
            return Response(
                {"detail": "Only an intended VM can be provisioned."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        tenant = self._tenant_or_403()
        body = request.data or {}
        dry_run = bool(body.get("dry_run"))
        if body.get("pipeline_id"):
            return self._provision_pipeline(request, vm, tenant, body["pipeline_id"], dry_run)
        tid = body.get("target_id")
        try:
            target = AutomationTarget.objects.filter(
                id=tid, tenant=tenant, enabled=True
            ).first() if tid else None
        except (ValueError, DjangoValidationError):
            target = None
        if target is None:
            return Response({"target_id": "Unknown or disabled target."},
                            status=drf_status.HTTP_400_BAD_REQUEST)
        if not target_covers(target, "virtualmachine"):
            return Response(
                {"target_id": f"{target.name} does not take virtual machines."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        run = enqueue_deploy(
            target, [vm.id], event="provision", object_type="virtualmachine",
            user=request.user, dry_run=dry_run,
        )
        from integrations.provision import audit_provision

        audit_provision(request, vm, target, run)
        from integrations.api import DeployRunSerializer

        return Response({"kind": "target", **DeployRunSerializer(run).data}, status=202)

    def _provision_pipeline(self, request, vm, tenant, pipeline_id, dry_run):
        """Provision through a pipeline: the same provision grant on the VM,
        and every step's target must take virtual machines."""
        from integrations.pipelines_api import (
            DeployPipelineRunSerializer,
            resolve_pipeline,
            start_for,
        )
        from integrations.provision import audit_provision

        pipeline, err = resolve_pipeline(request, tenant, pipeline_id, "virtualmachine")
        if err:
            return err
        prun, err = start_for(request, pipeline, [vm.id], object_type="virtualmachine",
                              dry_run=dry_run)
        if err:
            return err
        audit_provision(request, vm, pipeline, prun)
        return Response(
            {"kind": "pipeline",
             **DeployPipelineRunSerializer(prun, context={"request": request}).data},
            status=202,
        )

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return VirtualMachineMiniSerializer
        return VirtualMachineSerializer

    def get_queryset(self):
        # The hypervisor's power state lives on the integrations-side tracking
        # row. Annotate it rather than walking the relation in the serializer,
        # which would cost a query per row on the list endpoint. `integrations`
        # imports `api`, never the reverse, so the import stays local.
        from integrations.models import VirtChange, VirtGuest
        from profiles.models import DeviceProfileAssignment

        latest = VirtGuest.objects.filter(vm=OuterRef("pk")).order_by(
            "-last_seen_at"
        )
        # Provenance: a synced VM should say so on its own page, and the
        # source's page should be able to list what it syncs.
        latest_src = latest.values("source__name")[:1]
        # A route under one VM reads the address count by index
        # (api.ip_usage); the VM page's read also its tab counts in the one
        # query (api.detail_counts).
        one = bool(getattr(self, "kwargs", {}).get(self.lookup_url_kwarg or self.lookup_field))
        # The slim row and the rail read no disks, drift or install counts
        # (#487); ``include`` of one of those takes the full row.
        slim = self.action in ("table_facets", "table_ids") or (
            self.is_table_view() and not self.table_uses_full_queryset()
        )
        qs = (
            super()
            .get_queryset()
            .select_related("cluster", "device", "site", "site__region", "primary_ip",
                            # Serialised inline; a 2,000-row list would
                            # otherwise fire one query per VM for it.
                            "group", "platform", "platform__eol_mapping",
                            # The nested cluster renders its status (#427).
                            "cluster__status", "represents_device")
            .prefetch_related(
                TAGS,
                # A plain list on a list page (#483); a manager on one VM,
                # whose write responses read it fresh.
                (
                    listed.prefetch(
                        "device_profile_assignments",
                        DeviceProfileAssignment.objects.select_related("profile"),
                    )
                    if self.action == "list" or slim
                    else "device_profile_assignments__profile"
                ),
            )
            .annotate(
                power_state=Subquery(latest.values("power_state")[:1]),
                power_state_at=Subquery(latest.values("last_seen_at")[:1]),
                missing_since=Subquery(latest.values("missing_since")[:1]),
                synced_from=Subquery(latest_src),
                synced_from_id=Subquery(latest.values("source_id")[:1]),
                # Installed software's soonest end (#436), for Next end of life.
                **software_end_annotations("virtual_machine"),
            )
        )
        if not slim:
            qs = qs.prefetch_related(
                # `disks` is serialised inline, so without this the list
                # endpoint fires one query per VM.
                listed.prefetch("disks") if self.action == "list" else "disks",
            ).annotate(
                install_count_annotated=_count_of(InstalledSoftware, "virtual_machine"),
                # Open review items for this VM - a hypervisor disagreement the
                # operator hasn't resolved. Annotated so a list of VMs doesn't
                # fan out one query per row.
                drift_count=Coalesce(
                    Subquery(
                        VirtChange.objects.filter(vm=OuterRef("pk"), ignored=False)
                        .values("vm")
                        .annotate(n=Count("id"))
                        .values("n")[:1]
                    ),
                    0,
                ),
            )
        elif self.is_table_view():
            qs = self.table_include_needs(qs)
        if self.action == "retrieve":
            qs = qs.annotate(**detail_counts.vm_annotations())
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(
                    description__icontains=s
                ) | qs.filter(cf_text_q(qs.model, s))
            power = self.request.query_params.get("power")
            if power:
                qs = qs.filter(power_state=power)
            src = self.request.query_params.get("virt_source")
            if src:
                qs = qs.filter(virt_guests__source_id=src).distinct()
            host = self.request.query_params.get("device")
            if host:
                # VMs running on this hypervisor host (#54).
                qs = qs.filter(device_id=host)
            cluster = self.request.query_params.get("cluster")
            if cluster:
                qs = qs.filter(cluster_id=cluster)
            group = self.request.query_params.get("group")
            if group:
                qs = qs.filter(group_id=group)
            site = self.request.query_params.get("site")
            if site:
                qs = qs.filter(site_id=site)
            intended = self.request.query_params.get("intended")
            if intended in ("true", "1", "false", "0"):
                qs = qs.filter(intended=intended in ("true", "1"))
            rep = self.request.query_params.get("represents_device")
            if rep:
                qs = qs.filter(represents_device_id=rep)
            vmid = self.request.query_params.get("vmid")
            if vmid:
                if not vmid.isdecimal():
                    raise ValidationError({"vmid": "A whole number."})
                qs = qs.filter(vmid=int(vmid))
            # VMs whose *cluster* sits at a site - they run there even when the
            # cluster's site was not applied to them (see Cluster.
            # apply_site_to_vms). Lets a site page show what it hosts.
            cluster_site = self.request.query_params.get("cluster_site")
            if cluster_site:
                qs = qs.filter(cluster__site_id=cluster_site)
            for k, f in (("role", "role_id"), ("platform", "platform_id")):
                v = self.request.query_params.get(k)
                if v:
                    qs = qs.filter(**{f: v})
            from compliance.eol import apply_status_filter

            qs = apply_status_filter(qs, self.request, "platform__eol_mapping__")
            # ?software_target=on|off|unknown (#395).
            qs = software_target.apply_filter(qs, self.request)
            # ?software_version= / ?software_version_source= (#451).
            qs = software_versions.apply_list_filters(qs, self.request)
            # Vulnerabilities (#451), as on the device list.
            from discovery import host_updates
            from vulnerabilities import host_columns

            qs = host_columns.apply_filters(qs, self.request, "virtual_machine")
            # ?os_updated_older_than=<days>, and the day of the newest update.
            qs = host_updates.for_list(qs, self.request)
            if self.is_table_view():
                qs = host_columns.annotate(qs, self.request, "virtual_machine")
            if self.is_table_view() or self.action == "retrieve":
                qs = host_columns.annotate_summary(qs, self.request, "virtual_machine")
        return qs


class VirtualDiskViewSet(TenantScopedViewSet):
    """A VM's virtual disks. Tenant and site come through the VM, as for VM
    interfaces. Sync prunes only the rows it created, and never on an
    intended VM."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"vm_id": "vm", "virtual_machine_id": "vm"}

    queryset = VirtualDisk.objects.select_related("vm__status").order_by("vm__name", "key")
    serializer_class = VirtualDiskSerializer
    pagination_class = StandardPagination
    tenant_field = "vm__tenant"

    def perform_create(self, serializer):
        # The tenant is the VM's; the scoped vm_id field already checked it.
        serializer.save()

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            vm = self.request.query_params.get("vm")
            if vm:
                qs = qs.filter(vm_id=vm)
        return qs


class VMInterfaceViewSet(ComponentBulkMixin, TenantScopedViewSet):
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"vm_id": "vm", "virtual_machine_id": "vm"}
    queryset = VMInterface.objects.select_related("parent").order_by(
        NATURAL_NAME
    )
    serializer_class = VMInterfaceSerializer
    pagination_class = StandardPagination
    # A name is unique per VM - the bulk rename/clone probe checks within it.
    bulk_name_scope_field = "vm_id"
    # Tenant is reached through the VM (VMInterface has no direct tenant FK).
    tenant_field = "vm__tenant"
    bulk_str_fields = ("mode", "description")
    bulk_bool_fields = ("enabled",)
    bulk_int_fields = ("mtu",)
    bulk_fk_fields = {"vlan_id": VLAN, "vrf_id": VRF}
    bulk_tags = True

    def perform_create(self, serializer):
        # VM is supplied in the payload; tenant is implied by it. Just save.
        serializer.save()

    def perform_update(self, serializer):
        super().perform_update(serializer)
        forget_visible(serializer.instance)

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("vm__status", "vlan", "vrf")
            .prefetch_related(
                TAGS, "tagged_vlans", "circuit_terminations__circuit",
                assigned_ips_prefetch(
                    self.request, _get_active_tenant(self.request),
                    fk="assigned_vm_interface",
                ),
            )
        )
        if self.request:
            vm = self.request.query_params.get("vm")
            if vm:
                qs = qs.filter(vm_id=vm)
        return qs


# ─── Racks ───────────────────────────────────────────────────────────────────
class RackRoleViewSet(_SlugCatalogViewSet):
    queryset = RackRole.objects.all().order_by(NATURAL_NAME)
    serializer_class = RackRoleSerializer
    model = RackRole
    count_rel = "racks"

    def get_queryset(self):
        qs = TenantScopedViewSet.get_queryset(self)
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.annotate(
            rack_count_annotated=_visible_n(self, "racks"),
        ).order_by(NATURAL_NAME)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return RackRoleMiniSerializer
        return RackRoleSerializer

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.racks.count()
        if n:
            return Response(
                {"detail": f"{n} rack{'s' if n != 1 else ''} use this role."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return TenantScopedViewSet.destroy(self, request, *args, **kwargs)


class RackTypeViewSet(TenantScopedViewSet):
    """Rack model catalog - manufacturer/model profiles whose dims pre-fill
    the rack form and whose accessories can stamp 0U strips onto new racks."""

    queryset = RackType.objects.select_related("manufacturer", "kit").prefetch_related(
        TAGS, "accessories__device_type__manufacturer"
    ).order_by(NATURAL_NAME)
    serializer_class = RackTypeSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = TenantScopedViewSet.get_queryset(self)
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) \
                    | qs.filter(manufacturer__name__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            m = self.request.query_params.get("manufacturer")
            if m:
                qs = qs.filter(manufacturer_id=m)
        return qs.annotate(rack_count_annotated=_visible_n(self, "racks")) \
            .order_by(NATURAL_NAME)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return RackTypeMiniSerializer
        return RackTypeSerializer

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        _check_unique_name(RackType, serializer, tenant, "rack type")
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        _check_unique_name(RackType, serializer, self._tenant_or_403(), "rack type")
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.racks.count()
        if n:
            return Response(
                {"detail": f"{n} rack{'s' if n != 1 else ''} use this type."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return TenantScopedViewSet.destroy(self, request, *args, **kwargs)


class RackTypeAccessoryViewSet(TenantScopedViewSet):
    """Accessory strips on a rack type - scoped through the type's tenant,
    like floor-plan trays through their plan."""

    queryset = RackTypeAccessory.objects.select_related(
        "rack_type", "device_type__manufacturer"
    ).order_by("order", "label")
    serializer_class = RackTypeAccessorySerializer
    pagination_class = StandardPagination
    tenant_field = None

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(rack_type__tenant=tenant)
        if self.request:
            rt = self.request.query_params.get("rack_type")
            if rt:
                qs = qs.filter(rack_type_id=rt)
        return restrict_for_view(self, qs)

    def perform_create(self, serializer):
        if serializer.validated_data.get("rack_type") is None:
            raise ValidationError({"rack_type_id": "This field is required."})
        serializer.save()


class CabinetRoleViewSet(_SlugCatalogViewSet):
    queryset = CabinetRole.objects.all().order_by(NATURAL_NAME)
    serializer_class = CabinetRoleSerializer
    model = CabinetRole
    count_rel = "cabinets"

    def get_queryset(self):
        qs = TenantScopedViewSet.get_queryset(self)
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(Q(name__icontains=s) | Q(description__icontains=s))
        return qs.annotate(
            cabinet_count_annotated=_visible_n(self, "cabinets"),
        ).order_by(NATURAL_NAME)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return CabinetRoleMiniSerializer
        return CabinetRoleSerializer

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.cabinets.count()
        if n:
            return Response(
                {"detail": f"{n} cabinet{'s use' if n != 1 else ' uses'} this role."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return TenantScopedViewSet.destroy(self, request, *args, **kwargs)


class CabinetTypeViewSet(TenantScopedViewSet):
    """Enclosure models - the plate and box sizes a new cabinet copies."""

    queryset = CabinetType.objects.select_related("manufacturer").prefetch_related(
        TAGS, "rail_templates", "duct_templates", "hole_templates"
    ).order_by(NATURAL_NAME)
    serializer_class = CabinetTypeSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        from .topology_views import _uuid_param

        qs = TenantScopedViewSet.get_queryset(self)
        if self.request:
            params = self.request.query_params
            s = params.get("search", "").strip()
            if s:
                qs = qs.filter(
                    Q(name__icontains=s) | Q(manufacturer__name__icontains=s)
                    | Q(description__icontains=s)
                )
            manufacturer = _uuid_param(params, "manufacturer")
            if manufacturer:
                qs = qs.filter(manufacturer_id=manufacturer)
        return qs.annotate(
            cabinet_count_annotated=_visible_n(self, "cabinets")
        ).order_by(NATURAL_NAME)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return CabinetTypeMiniSerializer
        return CabinetTypeSerializer

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        _check_unique_name(CabinetType, serializer, tenant, "cabinet type")
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        _check_unique_name(CabinetType, serializer, self._tenant_or_403(), "cabinet type")
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.cabinets.count()
        if n:
            return Response(
                {"detail": f"{n} cabinet{'s use' if n != 1 else ' uses'} this type."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return TenantScopedViewSet.destroy(self, request, *args, **kwargs)


def _models_answer(request, devices):
    """``{devices: {id: model}}``: the uploaded 3D model of each of
    ``devices`` the caller may view, under the scene's rules
    (api.scene_geo) - a cabinet's insides and a station's modules."""
    from auth_api import rbac

    from .model_3d import effective, installed_parts

    tenant = _get_active_tenant(request)
    rows = list(
        rbac.restrict_queryset(
            devices.filter(tenant=tenant), request.user, tenant, "device", "view",
        ).select_related("device_type")
    )
    installed_parts(rows, request.user, tenant)
    types = scene_geo.viewable_type_ids(request.user, tenant, rows)
    out = {}
    for d in rows:
        model = effective(d, type_viewable=d.device_type_id in types, generate=False)
        if model:
            out[str(d.id)] = model
    return Response({"devices": out})


class CabinetViewSet(ImageAttachmentMixin, TenantScopedViewSet):
    """DIN-rail enclosures at a site (#277)."""

    queryset = Cabinet.objects.all().order_by(natural("site__name"), NATURAL_NAME)
    serializer_class = CabinetSerializer
    pagination_class = StandardPagination
    # Arranging moves devices, not the cabinet: seeing the cabinet is enough
    # here, and the action demands change on every device it moves. A PDF of
    # the plate is a way of looking at the cabinet.
    rbac_action_map = {"arrange": "view", "export_pdf": "view", "export_pdf_file": "view"}

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return CabinetMiniSerializer
        return CabinetSerializer

    def get_queryset(self):
        from .models import Document
        from .topology_views import _uuid_param

        documents = (
            Document.objects.filter(object_type="api.cabinet", object_id=OuterRef("pk"))
            .order_by()
            .values("object_id")
            .annotate(n=Count("pk"))
            .values("n")
        )
        qs = (
            super().get_queryset()
            .select_related(
                "site", "site__region", "location", "room", "role", "status",
                "cabinet_type__manufacturer",
            )
            .prefetch_related(TAGS, "rails", "ducts", "holes")
            .annotate(document_n=Coalesce(Subquery(documents), 0),
                      device_n=_visible_n(self, "devices"))
        )
        if self.request:
            params = self.request.query_params
            s = params.get("search", "").strip()
            if s:
                qs = qs.filter(
                    Q(name__icontains=s) | Q(facility_id__icontains=s)
                    | Q(description__icontains=s) | cf_text_q(qs.model, s)
                )
            for param, field in (("site", "site_id"), ("location", "location_id"),
                                 ("room", "room_id"),
                                 ("role", "role_id"), ("status", "status_id"),
                                 ("cabinet_type", "cabinet_type_id")):
                value = _uuid_param(params, param)
                if value:
                    qs = qs.filter(**{field: value})
        return qs

    def destroy(self, request, *args, **kwargs):
        cabinet = self.get_object()
        n = Device.objects.filter(din_rail__cabinet=cabinet).count()
        if n:
            return Response(
                {"detail": f"{n} device{'s are' if n != 1 else ' is'} on its rails"
                           " - take them off first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="arrange")
    def arrange(self, request, pk=None):
        """Move devices already in this cabinet onto its rails in one save:
        ``{"placements": [{device_id, din_rail_id, din_offset_mm}]}``, checked
        as a whole so devices can swap places (``api.din.arrange``). Needs
        change on every device it moves."""
        import uuid

        from auth_api import rbac

        from . import din

        cabinet = self.get_object()
        if not isinstance(request.data, dict):
            return Response({"detail": "Expected a JSON object."}, status=400)
        placements = request.data.get("placements")
        ids = set()
        for p in placements if isinstance(placements, list) else ():
            try:
                ids.add(uuid.UUID(str(p.get("device_id"))))
            except (AttributeError, TypeError, ValueError):
                continue
        if ids and not request.user.is_superuser:
            mine = Device.objects.filter(cabinet=cabinet, pk__in=ids)
            allowed = rbac.restrict_queryset(
                mine, request.user, _get_active_tenant(request), "device", "change")
            if allowed.count() != mine.count():
                raise PermissionDenied("You may not move one of these devices.")
        with transaction.atomic():
            moved = din.arrange(cabinet, placements)
        return Response({"devices": [
            {"id": str(d.id), "din_rail_id": str(d.din_rail_id) if d.din_rail_id else None,
             "din_offset_mm": d.din_offset_mm}
            for d in moved
        ]})

    @extend_schema(
        summary="The 3D models of a cabinet's devices, as the 3D room draws them",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "`devices`: the 3D model drawn for each device in the cabinet the "
                "caller may view, by device id - the same object a racked device "
                "carries in a floor-plan scene (`model`). A device without an "
                "uploaded model is left out."
            ),
        ),
    )
    @action(detail=True, methods=["get"], url_path="models")
    @revision_scope.scoped
    def device_models(self, request, pk=None):
        """The models an opened cabinet draws on its rails (#277), fetched with
        its insides: only the devices the caller may view, an inherited model
        at its type's URL only when the caller may view the type (the scene's
        rule, api.scene_geo). Never a generated model: a DIN device with no
        upload keeps its photo box."""
        cabinet = self.get_object()
        return _models_answer(request, Device.objects.filter(cabinet=cabinet))

    @extend_schema(
        summary="The cables in a cabinet, as the 3D views draw them",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "`cables`: every cable the caller may view with an end on a device in "
                "the cabinet: `id`, `label`, `type`, `color`, `outer_diameter_mm`, "
                "`min_bend_mm` and its `ends`. An end has `end` (A or B), `inside` "
                "(on a device in this cabinet), `device`, `device_name` and `port`; "
                "one on a device the caller may not view has `hidden` and no names, "
                "one on a power feed or a circuit no device. "
                "`hidden_count`: the cables left out. `model_ports`: where the ports "
                "are on the 3D models, by device id."
            ),
        ),
    )
    @action(detail=True, methods=["get"], url_path="cables")
    @revision_scope.scoped
    def cables(self, request, pk=None):
        """The cables at the devices in this cabinet, and where they end."""
        from . import cabinet_cables

        return Response(cabinet_cables.payload(
            self.get_object(), request.user, _get_active_tenant(request)))

    @action(detail=True, methods=["post"], url_path="sync-from-type")
    def sync_from_type(self, request, pk=None):
        """Re-align this cabinet with its type - the twin of the rack action.

        ``apply`` false (default) answers the difference only; true copies the
        type's sizes and adds or moves the rails, wiring ducts and cable holes its
        templates name (``sizes``, ``rails``, ``ducts`` and ``holes``, all
        true by default, narrow it). Never removes one: an extra rail is somebody's real rail. Refused as a whole when the
        result would not fit the plate."""
        from auth_api import rbac

        from . import din

        cabinet = self.get_object()
        if not rbac.can_act_on(request.user, _get_active_tenant(request), "cabinet",
                               "change", cabinet):
            raise PermissionDenied("cabinet.change required.")
        if cabinet.cabinet_type_id is None:
            return Response({"detail": "This cabinet has no type to sync from."},
                            status=drf_status.HTTP_400_BAD_REQUEST)
        if not request.data.get("apply"):
            return Response({"applied": False, "diff": din.diff_cabinet_from_type(cabinet)})
        with transaction.atomic():
            din.sync_cabinet_from_type(
                cabinet,
                sizes=bool(request.data.get("sizes", True)),
                rails=bool(request.data.get("rails", True)),
                ducts=bool(request.data.get("ducts", True)),
                holes=bool(request.data.get("holes", True)),
            )
        return Response({"applied": True, "diff": din.diff_cabinet_from_type(cabinet)})

    @elevation_pdf.pdf_schema("cabinet")
    @action(detail=True, methods=["post"], url_path="export/pdf")
    def export_pdf(self, request, pk=None):
        """The cabinet's plate, as the page drew it, on one sheet of paper
        with a title block written from the cabinet (api.elevation_pdf)."""
        return elevation_pdf.export_pdf(request, self.get_object(), "cabinet")

    @elevation_pdf.pdf_file_schema("cabinet")
    @action(detail=True, methods=["get"], url_path=r"export/pdf/(?P<token>[A-Za-z0-9_-]+)")
    def export_pdf_file(self, request, pk=None, token=None):
        """The PDF an ``export/pdf/?print=1`` kept, behind its print link."""
        return elevation_pdf.export_pdf_file(request, self.get_object(), "cabinet", token)


RACK_INCLUDE_PARAMETER = OpenApiParameter(
    name="include",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.QUERY,
    description=(
        "`ports`: each rack carries `ports` and `panel_ports`, its counted ports "
        "split as the capacity figures split them. Without it both are null."
    ),
)


@extend_schema_view(
    list=extend_schema(parameters=[
        OpenApiParameter(
            name="floor_plan",
            type=OpenApiTypes.UUID,
            location=OpenApiParameter.QUERY,
            description=(
                "Only the racks the tiles of this floor plan stand for; none unless "
                "you may view the plan."
            ),
        ),
        OpenApiParameter(
            name="cooling_capability",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description=(
                "What the rack's cooling takes: air, hybrid, liquid, immersion, "
                "or none for not recorded."
            ),
        ),
        OpenApiParameter(
            name="cooling_free_w_gte",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            description=(
                "Racks whose cooling capacity less their allocated heat is at "
                "least this many watts; racks without a capacity are left out."
            ),
        ),
        RACK_INCLUDE_PARAMETER,
    ]),
    retrieve=extend_schema(parameters=[RACK_INCLUDE_PARAMETER]),
)
class RackViewSet(TableListMixin, SafeBulkDeleteMixin, ImageAttachmentMixin, TenantScopedViewSet):
    queryset = Rack.objects.all().order_by(natural("site__name"), NATURAL_NAME)
    serializer_class = RackSerializer
    pagination_class = StandardPagination
    # Server paging, sorting and facets for the list page (#549).
    table_spec = list_specs.RACK_TABLE
    # A PDF of the elevation is a way of looking at the rack.
    rbac_action_map = {"export_pdf": "view", "export_pdf_file": "view",
                       "bulk_delete": "delete"}

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            from .serializers import RackMiniSerializer
            return RackMiniSerializer
        return RackSerializer

    def get_queryset(self):
        # Everything the serializer's figures read (units, weight, power,
        # ports, documents) is fetched per page here: the racked devices with
        # their type, role, port draws and an outlet count, plus a document
        # count per rack - a page of racks costs the same whatever sits in
        # them (#188).
        from .models import Document

        if self.action in ("scene", "cords", "connected", "export_pdf_file", "move", "kit_model"):
            # The scene loads its own geometry (api.scene_geo), and a print
            # link only checks the rack is still in view; the figures below
            # would only be thrown away.
            return super().get_queryset()
        documents = (
            Document.objects.filter(object_type="api.rack", object_id=OuterRef("pk"))
            .order_by()
            .values("object_id")
            .annotate(n=Count("pk"))
            .values("n")
        )
        qs = (
            super().get_queryset()
            .select_related(
                "site", "site__region", "role", "location", "room", "status",
                "rack_type__manufacturer", "rack_type__kit", "kit",
            )
            .prefetch_related(TAGS, capacity.racked_devices_prefetch(), "power_feeds", "cooling_feeds")
            .annotate(document_n=Coalesce(Subquery(documents), 0))
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(facility_id__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            site = self.request.query_params.get("site")
            if site:
                qs = qs.filter(site_id=site)
            qs = self._cooling_filters(qs)
            # VMs whose *cluster* sits at a site - they run there even when the
            # cluster's site was not applied to them (see Cluster.
            # apply_site_to_vms). Lets a site page show what it hosts.
            cluster_site = self.request.query_params.get("cluster_site")
            if cluster_site:
                qs = qs.filter(cluster__site_id=cluster_site)
            location = self.request.query_params.get("location")
            if location:
                qs = qs.filter(location_id=location)
            from .topology_views import _uuid_param

            room = _uuid_param(self.request.query_params, "room")
            if room:
                qs = qs.filter(room_id=room)
            role = self.request.query_params.get("role")
            if role:
                qs = qs.filter(role_id=role)
            rack_type = self.request.query_params.get("rack_type")
            if rack_type:
                qs = qs.filter(rack_type_id=rack_type)
            floor_plan = self.request.query_params.get("floor_plan")
            if floor_plan:
                qs = self._on_floor_plan(qs, floor_plan)
        return qs

    def _cooling_filters(self, qs):
        """``?cooling_capability=`` - what the rack's cooling takes (``none``:
        not recorded) - and ``?cooling_free_w_gte=`` - the racks whose
        cooling capacity less their allocated heat is at least that many
        watts: the racks that can still take a load (#434)."""
        from .dcim_choices import COOLING_CAPABILITY_CHOICES

        params = self.request.query_params
        capability = params.get("cooling_capability")
        if capability:
            known = [value for value, _label in COOLING_CAPABILITY_CHOICES]
            if capability not in (*known, "none"):
                raise ValidationError(
                    {"cooling_capability": f"One of {', '.join(known)} or none."})
            qs = qs.filter(cooling_capability="" if capability == "none" else capability)
        raw = params.get("cooling_free_w_gte")
        if raw not in (None, ""):
            try:
                watts = int(raw)
            except (TypeError, ValueError):
                raise ValidationError(
                    {"cooling_free_w_gte": "A whole number of watts."}) from None
            # The rows' cooling_free_w in SQL (api.capacity), in the list's
            # own query - only when asked for, as it walks every device.
            qs = qs.annotate(
                cooling_free_annotated=capacity.cooling_free_annotation()
            ).filter(cooling_free_annotated__gte=watts)
        return qs

    def _on_floor_plan(self, qs, raw):
        """The racks the tiles of one floor plan stand for (#247) - none
        unless the caller may view that plan in the active tenant."""
        from auth_api import rbac

        from .topology_views import _parse_uuid
        from .views import _get_active_tenant

        tenant = _get_active_tenant(self.request)
        plans = rbac.restrict_queryset(
            FloorPlan.objects.filter(tenant=tenant, pk=_parse_uuid(raw, "floor_plan")),
            self.request.user, tenant, "floorplan", "view",
        )
        tiles = FloorPlanTile.objects.filter(floor_plan__in=plans, rack__isnull=False)
        return qs.filter(pk__in=tiles.values("rack_id"))

    def _include_ports(self) -> bool:
        """``?include=ports``: each rack carries its ``ports`` and
        ``panel_ports`` (#247)."""
        if not self.request or self.action not in ("list", "retrieve"):
            return False
        raw = self.request.query_params.get("include") or ""
        return "ports" in {token.strip() for token in raw.split(",")}

    def get_serializer(self, *args, **kwargs):
        # The port figures of every rack on the page in one go - eight
        # grouped queries for the page, never a round per rack.
        if args and args[0] is not None and self._include_ports():
            from core.effective_settings import port_count_virtual

            from .views import _get_active_tenant

            data = args[0]
            racks = [data] if isinstance(data, Rack) else list(data)
            kwargs.setdefault("context", self.get_serializer_context())
            kwargs["context"]["rack_ports"] = capacity.rack_port_split(
                racks, count_virtual=port_count_virtual(_get_active_tenant(self.request))
            )
            args = (data if isinstance(data, Rack) else racks, *args[1:])
        return super().get_serializer(*args, **kwargs)

    @action(detail=True, methods=["post"], url_path="sync-from-type")
    def sync_from_type(self, request, pk=None):
        """Re-align this rack with its rack type - the rack twin of the
        device action.

        ``apply=false`` (default) → dry-run: the dimension drift and the
        accessories this rack is missing, so the UI can preview.
        ``apply=true`` → copy the dims and stamp the missing strips.
        ``dims`` / ``accessories`` (both default true) narrow what applies.

        Never deletes: an "extra" strip in the diff is somebody's real,
        cabled PDU. Adding a strip creates a device, so that half needs
        device-add scope at the rack's site.
        """
        from auth_api import rbac

        from .models import diff_rack_from_type, sync_rack_from_type
        from .views import _get_active_tenant

        rack = self.get_object()
        tenant = _get_active_tenant(request)
        if not rbac.can_act_on(request.user, tenant, "rack", "change", rack):
            raise PermissionDenied("rack.change required.")
        if rack.rack_type_id is None:
            return Response(
                {"detail": "This rack has no rack type to sync from."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )

        diff = diff_rack_from_type(rack)
        if not bool(request.data.get("apply")):
            return Response({"applied": False, "diff": diff})

        dims = bool(request.data.get("dims", True))
        accessories = bool(request.data.get("accessories", True))
        if accessories and diff.get("accessories", {}).get("add"):
            # Stamping writes devices - same gate as the create-time stamp.
            scope = rbac.site_scope(request.user, tenant, "device", "add")
            if scope is not None and not (
                rack.site_id is not None and rack.site_id in scope
            ):
                raise PermissionDenied(
                    "Adding accessories requires permission to add devices "
                    "at this rack's site."
                )
        result = sync_rack_from_type(rack, dims=dims, accessories=accessories)
        return Response({"applied": True, "diff": diff, "result": result})

    @extend_schema(
        summary="Move a rack to another site together with its devices",
        request=RackMoveSerializer,
        parameters=[
            OpenApiParameter(
                name="dry_run", type=OpenApiTypes.BOOL, location=OpenApiParameter.QUERY,
                description="Report what the move would do and write nothing.",
            ),
        ],
        responses={
            200: OpenApiResponse(
                response=OpenApiTypes.OBJECT,
                description=(
                    "`rack`, `from_site`, `to_site`, `to_location`; `devices` that "
                    "go along (`id`, `name`, `position`, `face`, `mount`, `racked`); "
                    "`cleared.floor_plan_tiles`; `blockers` (`code`, `message`); "
                    "`can_move`; `moved`."
                ),
            ),
            409: OpenApiResponse(
                response=OpenApiTypes.OBJECT,
                description="Something blocks the move: the same body with `detail`.",
            ),
        },
    )
    @action(detail=True, methods=["post"], url_path="move")
    def move(self, request, pk=None):
        """Move the rack and every device in it to another site in one
        transaction, keeping positions and faces (#394). Each device's site
        and location become the rack's. Anything still tied to the old site
        blocks the move and is listed (api.rack_move); a floor-plan placement
        at the old site is cleared. Needs change on the rack and on every
        device it moves, at both sites."""
        from . import rack_move, rack_units

        rack = self.get_object()
        tenant = self._tenant_or_403()
        ser = RackMoveSerializer(
            data=request.data, context={**self.get_serializer_context(), "rack": rack}
        )
        ser.is_valid(raise_exception=True)
        site, location = ser.validated_data["site"], ser.validated_data.get("location")
        dry_run = str(request.query_params.get("dry_run", "")).lower() in ("1", "true", "yes")

        with transaction.atomic():
            rack_units.lock_rack(rack)
            plan = rack_move.plan(rack, site, location,
                                  user=request.user, tenant=tenant)
            self._authorize_move(plan, tenant)
            if dry_run:
                return Response(rack_move.payload(plan, moved=False))
            if plan.blockers:
                n = len(plan.blockers)
                body = rack_move.payload(plan, moved=False)
                body["detail"] = (
                    f"The rack can't move: {n} thing{'s' if n != 1 else ''} "
                    "tie it to its site."
                )
                return Response(body, status=drf_status.HTTP_409_CONFLICT)
            body = rack_move.payload(plan, moved=False)
            rack_move.apply(plan)
            self._assert_moved_in_scope(plan, tenant)
        body["moved"] = True
        return Response(body)

    def _authorize_move(self, plan, tenant):
        """Change on every device that goes along and on the cleared floor-
        plan tiles where they are now, and change on racks and devices at the
        new site. The rack itself is already a change-scoped lookup."""
        from auth_api import rbac
        from auth_api.object_types import is_registered

        user = self.request.user
        if user.is_superuser:
            return
        ids = plan.device_ids
        if ids and rbac.restrict_queryset(
            Device.objects.filter(pk__in=ids), user, tenant, "device", "change"
        ).count() != len(ids):
            raise PermissionDenied("You may not change every device this move takes along.")
        for slug in ("rack", "device") if ids else ("rack",):
            scope = rbac.site_scope(user, tenant, slug, "change")
            if scope is not None and plan.site.pk not in scope:
                raise PermissionDenied(f"You may not change {slug}s at {plan.site.name}.")
        tiles = [t.pk for t in plan.tiles]
        if tiles and (not is_registered("floorplantile") or rbac.restrict_queryset(
            FloorPlanTile.objects.filter(pk__in=tiles), user, tenant, "floorplantile", "change"
        ).count() != len(tiles)):
            raise PermissionDenied(
                "You may not change the floor plan that places this rack.")

    def _assert_moved_in_scope(self, plan, tenant):
        """After the writes, in the same transaction: the rack and devices
        are still ones the caller may change, now at the new site - the same
        post-save guard an ordinary edit gets, constraints included."""
        from auth_api import rbac

        user = self.request.user
        if user.is_superuser:
            return
        ids = plan.device_ids
        rack_ok = rbac.restrict_queryset(
            Rack.objects.filter(pk=plan.rack.pk), user, tenant, "rack", "change"
        ).exists()
        devices_ok = not ids or rbac.restrict_queryset(
            Device.objects.filter(pk__in=ids), user, tenant, "device", "change"
        ).count() == len(ids)
        if not (rack_ok and devices_ok):
            raise PermissionDenied("The move would leave objects outside your permission scope.")

    def _viewable_devices(self, rack):
        """The rack's devices the caller may view (device view, row scope)."""
        from auth_api import rbac

        from .views import _get_active_tenant

        tenant = _get_active_tenant(self.request)
        return rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant, rack=rack),
            self.request.user, tenant, "device", "view",
        )

    @extend_schema(
        summary="The ports of a rack's devices: state, photo markers and totals",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "`rack`: `u_height`, `u_used`, `u_free`, `power`, `ports` and "
                "`count_virtual`. `devices`: per device the caller may view, its "
                "`ports` counts, its `face` (the face-ports payload, `drift` null), "
                "its physical `interfaces` as the faceplate draws them, its "
                "installed `modules`, the `components` its faceplate layout "
                "places, by kind, and whether SNMP may have `observed` its "
                "ports."
            ),
        ),
    )
    @action(detail=True, methods=["get"], url_path="port-state")
    def port_state(self, request, pk=None):
        """Every port in the rack in a fixed number of queries, for the rack
        page's Rack view (#248): per device, the counted ports, the photo
        markers resolved to real components (``face``, as
        ``/api/devices/face-ports/`` gives them), the physical interfaces
        with what the drawn faceplate colours and hovers them by, and what
        else that faceplate composes - the installed ``modules`` and the
        ``components`` a saved layout places (``api.port_state.
        FaceplateParts``) - so the page draws every device without a
        request of its own.

        The rack's totals count every device in it, as its U and power do;
        the per-device detail lists only the devices the caller may view and,
        as on the device page, only the interfaces they may view. A far end
        (``peer``) is blanked unless its device is one they may view."""
        from auth_api import rbac
        from core.effective_settings import port_count_virtual

        from .views import _get_active_tenant
        from .visible_ips import assigned_ips_prefetch

        rack = self.get_object()
        tenant = _get_active_tenant(request)
        count_virtual = port_count_virtual(tenant)
        ports = capacity.rack_ports(
            Device.objects.filter(tenant=tenant, rack=rack), count_virtual=count_virtual
        )
        devices = list(self._viewable_devices(rack).select_related("device_type"))
        tagged_n = (
            Interface.tagged_vlans.through.objects.filter(interface_id=OuterRef("pk"))
            .order_by()
            .values("interface_id")
            .annotate(n=Count("pk"))
            .values("n")
        )
        interfaces = list(rbac.restrict_queryset(
            component_queryset("interfaces", [d.id for d in devices])
            .select_related("vlan__zone", "lag")
            .prefetch_related(assigned_ips_prefetch(request, tenant), TAGS)
            .annotate(tagged_vlan_n=Coalesce(Subquery(tagged_n), 0)),
            request.user, tenant, "interface", "view",
        )) if devices else []
        # The same rows resolve the interface markers, so a port the caller
        # may not view stays an unresolved marker there too.
        loader = FacePortLoader(
            devices, rows={"interfaces": interfaces}, user=request.user, tenant=tenant
        )
        peers = PeerScope(request.user, tenant, loader.far_components())
        parts = FaceplateParts(devices, request.user, tenant)
        observed = snmp_observed(devices, tenant)
        listed: dict = {}
        for iface in interfaces:
            # The physical ports: what the device page's faceplate draws.
            if not iface.virtual:
                listed.setdefault(iface.device_id, []).append(
                    interface_state(iface, peer=peers.far_end)
                )
        space = capacity.rack_space(rack)
        return Response({
            "rack": {
                "id": str(rack.id),
                "u_height": space["u_height"],
                "u_used": space["u_used"],
                "u_free": space["u_free"],
                "power": capacity.rack_power(rack),
                "ports": ports["total"],
                "count_virtual": count_virtual,
            },
            "devices": {
                str(d.id): {
                    "ports": ports["devices"].get(d.id)
                    or dict.fromkeys(capacity.PORT_FIELDS, 0),
                    "face": loader.payload(d, peer=peers.far_end),
                    "interfaces": listed.get(d.id, []),
                    "modules": parts.modules(d),
                    "components": parts.components(d),
                    "observed": d.id in observed,
                }
                for d in devices
            },
        })

    @extend_schema(
        summary="One rack's 3D geometry, as the floor plan's 3D room draws it",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "The rack as a floor-plan scene tile carries it (`tile.rack`): its "
                "size and the positioned or side-mounted devices the caller may view, "
                "with `cords`: the cables between two ports of those devices."
            ),
        ),
    )
    @action(detail=True, methods=["get"], url_path="scene")
    @revision_scope.scoped
    def scene(self, request, pk=None):
        """This rack alone for a 3D view (#248): the same ``rack`` object a
        floor-plan scene tile carries (api.scene_geo), its devices limited to
        the ones the caller may view."""
        rack = self.get_object()
        loaded = scene_geo.load_racks(
            Rack.objects.filter(pk=rack.pk), devices=self._viewable_devices(rack)
        )[rack.pk]
        from .views import _get_active_tenant

        tenant = _get_active_tenant(request)
        types = scene_geo.prepare_rack_models([loaded], request.user, tenant)
        look_ctx = scene_geo.look_context(request.user, tenant)
        doc = scene_geo.rack_geo(
            loaded, scene_geo.image_url(request), scene_geo.power_feed_types([loaded]),
            types, look_ctx,
            scene_geo.ways_geo([loaded], request.user, tenant),
        )
        doc["managers"] = scene_geo.managers_geo([loaded], look_ctx)
        # The cables between two of its ports: only this view draws them.
        doc["cords"] = scene_geo.cords_geo(loaded.devices.all(), request.user, tenant)
        return Response(doc)

    @extend_schema(
        summary="The cables between two ports of one rack, for a 3D view",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="`cords`, as the rack's own `scene/` has them.",
        ),
    )
    @action(detail=True, methods=["get"], url_path="cords")
    def cords(self, request, pk=None):
        """The cables between two ports of the rack's devices that the caller
        may view, with what a 3D view draws a patch cord by. The floor plan's
        3D room asks for the racks near the camera."""
        rack = self.get_object()
        from .views import _get_active_tenant

        return Response({"cords": scene_geo.cords_geo(
            list(self._viewable_devices(rack)), request.user, _get_active_tenant(request))})

    @extend_schema(
        summary="The racks this rack has cables to, for a 3D view",
        request=None,
        parameters=[OpenApiParameter(
            "limit", OpenApiTypes.INT, OpenApiParameter.QUERY,
            default=scene_geo.CONNECTED_RACKS,
            description=f"How many racks to return, 1 to {scene_geo.CONNECTED_RACKS_MAX}.",
        )],
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "`total`: how many racks there are. `racks`: the first `limit` of them, "
                "the one with the most cables first, each with its `id`, `name`, "
                "`cable_count` and `cables` (as `cords/` has them, each end with its "
                "`rack`). Only cables, devices and racks the caller may view are in it "
                "or counted."
            ),
        ),
    )
    @action(detail=True, methods=["get"], url_path="connected")
    def connected(self, request, pk=None):
        """The racks with a cable straight to this one, with those cables, as
        the rack's 3D view puts them beside it."""
        rack = self.get_object()
        from .views import _get_active_tenant

        most = scene_geo.CONNECTED_RACKS_MAX
        raw = request.query_params.get("limit", str(scene_geo.CONNECTED_RACKS))
        if not raw.isdecimal() or not 1 <= int(raw) <= most:
            raise ValidationError({"limit": f"A whole number from 1 to {most}."})
        return Response(scene_geo.connected_geo(
            rack, list(self._viewable_devices(rack)), request.user,
            _get_active_tenant(request), int(raw)))

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path="kit-model")
    def kit_model(self, request, pk=None):
        """The rack kit this rack is built from (binary glTF; ``?far=1`` its
        far box), for a reader who may view the rack but not rack types
        (api.rack_kits.kit_doc)."""
        from django.http import Http404

        from .rack_kit_views import serve_kit
        from .rack_look import resolve

        rack = self.get_object()
        kit = resolve(rack)["kit"]
        if kit is None:
            raise Http404("No rack kit.")
        return serve_kit(kit, request)

    @elevation_pdf.pdf_schema("rack")
    @action(detail=True, methods=["post"], url_path="export/pdf")
    def export_pdf(self, request, pk=None):
        """The rack's elevation, as the page drew it, on one sheet of paper
        with a title block written from the rack (api.elevation_pdf)."""
        return elevation_pdf.export_pdf(request, self.get_object(), "rack")

    @elevation_pdf.pdf_file_schema("rack")
    @action(detail=True, methods=["get"], url_path=r"export/pdf/(?P<token>[A-Za-z0-9_-]+)")
    def export_pdf_file(self, request, pk=None, token=None):
        """The PDF an ``export/pdf/?print=1`` kept, behind its print link."""
        return elevation_pdf.export_pdf_file(request, self.get_object(), "rack", token)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.devices.count()
        if n:
            return Response(
                {"detail": f"{n} device{'s' if n != 1 else ''} are racked here - "
                           "remove them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    def bulk_blockers(self, rows) -> dict:
        """The single delete's rule, for all the rows in one query: a rack
        that still holds devices stays."""
        from django.db.models import Count

        held = dict(Rack.objects.filter(pk__in=[r.pk for r in rows])
                    .annotate(n=Count("devices")).filter(n__gt=0).values_list("pk", "n"))
        return {pk: f"{n} device{'s' if n != 1 else ''} are racked here - remove them first."
                for pk, n in held.items()}


# ─── Device roles + platforms ────────────────────────────────────────────────
class DeviceRoleViewSet(LocalCopyMixin, CatalogLocalityMixin, TenantScopedViewSet):
    """Device roles - global, or local to a site under enhanced site
    separation (CatalogLocalityMixin); a global role is copied to a site with
    ``copy`` (api.catalog_copies)."""

    queryset = DeviceRole.objects.all().order_by(NATURAL_NAME)
    serializer_class = DeviceRoleSerializer
    pagination_class = StandardPagination
    rbac_action_map = {**COPY_ACTIONS}
    copy_fields = ("color", "icon", "has_fov", "default_mount", "is_patch_panel",
                   "topology_photo_size", "config_template", "description")

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            from .serializers import DeviceRolePickerSerializer
            return DeviceRolePickerSerializer
        return DeviceRoleSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        if self.get_serializer_class() is DeviceRoleSerializer:
            # Counts, tags and the config template once per page (#444).
            qs = qs.select_related("config_template").prefetch_related(TAGS).annotate(
                device_count_annotated=_visible_n(self, "devices"),
                vm_count_annotated=_visible_n(self, "virtual_machines"),
            )
        return qs

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, DeviceRole)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(
            tenant=tenant, **self._site_default_kwargs(serializer, field_name="owning_site"))

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.devices.count() + obj.virtual_machines.count()
        if n:
            return Response(
                {"detail": f"{n} object{'s' if n != 1 else ''} use this role."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class PlatformGroupViewSet(TenantScopedViewSet):
    """Groupings of platforms (Windows, Linux, network NOS, …) - self-nesting."""

    queryset = PlatformGroup.objects.all().order_by(NATURAL_NAME)
    serializer_class = PlatformGroupSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return PlatformGroupMiniSerializer
        return PlatformGroupSerializer

    def get_queryset(self):
        qs = super().get_queryset().select_related("parent")
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.annotate(
            platform_count_annotated=_visible_n(self, "platforms"),
            child_count_annotated=_visible_n(self, "children"),
        ).order_by(NATURAL_NAME)

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, PlatformGroup)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.platforms.count()
        if n:
            return Response(
                {"detail": f"{n} platform{'s' if n != 1 else ''} belong to this "
                           "group - reassign or delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


# ─── Services ────────────────────────────────────────────────────────────────
class NATRuleViewSet(FieldWriteAllowList, CloneableMixin, TenantScopedViewSet):
    """NAT / port-forward documentation (#151)."""

    editable_str_fields = ("description",)
    queryset = NATRule.objects.all().order_by(NATURAL_NAME)
    serializer_class = NATRuleSerializer
    pagination_class = StandardPagination
    rbac_action_map = {"bulk_delete": "delete"}
    # The mapping is the identity; carry everything that describes it.
    clone_fields = ("device", "kind", "protocol", "external_ip",
                    "internal_ip", "source_prefix", "source_ip", "status")

    def get_queryset(self):
        qs = (
            super().get_queryset()
            # The source prefix's mini shape names its VRF, site and VLAN.
            .select_related("device", "status", "external_ip", "internal_ip",
                            "out_interface", "source_ip", "source_prefix", "source_prefix__vrf",
                            "source_prefix__site", "source_prefix__vlan")
            .prefetch_related(TAGS)
        )
        if not self.request:
            return qs
        s = self.request.query_params.get("search", "").strip()
        if s:
            qs = (
                qs.filter(name__icontains=s)
                | qs.filter(description__icontains=s)
                | qs.filter(external_ip__ip_address__icontains=s)
                | qs.filter(internal_ip__ip_address__icontains=s)
                | qs.filter(cf_text_q(qs.model, s))
            )
            # A port is what someone actually searches for on this page.
            if s.isdecimal():
                qs = qs | super().get_queryset().filter(
                    Q(external_ports__startswith=s)
                    | Q(internal_ports__startswith=s)
                )
        for key, field in (
            ("device", "device_id"),
            ("kind", "kind"),
            ("protocol", "protocol"),
            ("status", "status_id"),
            ("external_ip", "external_ip_id"),
            ("internal_ip", "internal_ip_id"),
        ):
            v = self.request.query_params.get(key)
            if v:
                qs = qs.filter(**{field: v})
        return qs.distinct()


class ServiceViewSet(TenantScopedViewSet):
    queryset = Service.objects.all().order_by(NATURAL_NAME)
    serializer_class = ServiceSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("tenant", "device__primary_ip", "virtual_machine__primary_ip",
                            "ip_address")
            .prefetch_related(TAGS, "check_assignments", "software__application")
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            for key, field in (("device", "device_id"), ("vm", "virtual_machine_id"),
                               ("ip_address", "ip_address_id")):
                v = self.request.query_params.get(key)
                if v:
                    qs = qs.filter(**{field: v})
        return qs

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._reconcile(serializer.instance)

    def perform_update(self, serializer):
        super().perform_update(serializer)
        self._reconcile(serializer.instance)

    def _reconcile(self, svc):
        """Keep the service's monitoring checks in step with its ``monitored``
        flag / ports / IP after any write."""
        from monitoring.service_checks import sync_service_checks

        sync_service_checks(svc, created_by=self.request.user)

    @action(detail=True, methods=["post"], url_path="monitor")
    def monitor(self, request, pk=None):
        """Turn on monitoring for the service and reconcile its checks - a
        convenience alias for ``PATCH {monitored: true}``. Kept for backward
        compatibility; the Services tab uses the flag directly."""
        from monitoring.service_checks import sync_service_checks

        svc = self.get_object()
        if not svc.monitored:
            svc.monitored = True
            svc.save(update_fields=["monitored", "updated_at"])
        result = sync_service_checks(svc, created_by=request.user)
        if result["ip"] is None:
            return Response(
                {"detail": "No IP to monitor - set the service's IP or a "
                           "primary IP on its device / VM."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        return Response(result)


# ─── Service templates (reusable service definitions) ────────────────────────
class ServiceTemplateViewSet(TenantScopedViewSet):
    queryset = ServiceTemplate.objects.all().order_by(NATURAL_NAME)
    serializer_class = ServiceTemplateSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            from .serializers import ServiceTemplateMiniSerializer
            return ServiceTemplateMiniSerializer
        return ServiceTemplateSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.select_related("application").prefetch_related(TAGS)

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, ServiceTemplate)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()


class IPRangeViewSet(TenantScopedViewSet):
    """CRUD for IP ranges, plus an ``available`` action that lists the free
    addresses inside the span (those not already registered as IPs in the
    same tenant + VRF)."""

    queryset = IPRange.objects.all()
    serializer_class = IPRangeSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("vrf", "role", "prefix", "status")
            .prefetch_related(TAGS)
            # Backs a DHCP exclusion? → serializer `dhcp` flag ("exclusion").
            # Reverse accessor - no integrations import.
            .annotate(dhcp_excl_n=Count("dhcp_exclusions", distinct=True))
            # A GROUP BY query ignores Meta.ordering: page in a stable order
            # (#488).
            .order_by("start_address", "end_address", "pk")
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = (
                    qs.filter(start_address__icontains=s)
                    | qs.filter(end_address__icontains=s)
                    | qs.filter(description__icontains=s)
                ) | qs.filter(cf_text_q(qs.model, s))
            for key, field in (
                ("vrf", "vrf_id"),
                ("status", "status"),
                ("role", "role_id"),
                ("prefix", "prefix_id"),
            ):
                v = self.request.query_params.get(key)
                if v:
                    qs = qs.filter(**{field: v})
        return qs

    @action(detail=True, methods=["get"], url_path="available")
    def available(self, request, pk=None):
        """List addresses in the range not yet recorded as IPs.

        Enumeration is capped (large/IPv6 ranges) - ``truncated`` flags when
        the list was cut short. ``size`` / ``used`` give the full accounting.
        """
        import ipaddress as ip

        LIMIT = 256
        rng = self.get_object()
        s, e = rng._start_ip, rng._end_ip
        if s is None or e is None or s.version != e.version or int(e) < int(s):
            return Response(
                {"detail": "Range has malformed start/end addresses."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        total = int(e) - int(s) + 1
        # Used = IPs in the same tenant+VRF whose address falls in the span.
        used_set = set()
        for row in (
            IPAddress.objects
            .filter(tenant_id=rng.tenant_id, vrf_id=rng.vrf_id)
            .only("ip_address")
        ):
            try:
                a = ip.ip_address(row.ip_address)
            except ValueError:
                continue
            if a.version == s.version and int(s) <= int(a) <= int(e):
                used_set.add(int(a))
        out = []
        cur = int(s)
        while cur <= int(e) and len(out) < LIMIT:
            if cur not in used_set:
                out.append(str(ip.ip_address(cur)))
            cur += 1
        return Response({
            "size": total,
            "used": len(used_set),
            "available": max(0, total - len(used_set)),
            "results": out,
            "truncated": cur <= int(e),
        })


# ─── RIRs + Aggregates ───────────────────────────────────────────────────────
class RIRViewSet(TenantScopedViewSet):
    queryset = RIR.objects.all().order_by(NATURAL_NAME)
    serializer_class = RIRSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return RIRMiniSerializer
        return RIRSerializer

    def get_queryset(self):
        qs = super().get_queryset().annotate(
            aggregate_count_annotated=_visible_n(self, "aggregates")
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by(NATURAL_NAME)

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, RIR)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.aggregates.count()
        if n:
            return Response(
                {"detail": f"{n} aggregate{'s' if n != 1 else ''} reference this "
                           "RIR - reassign or delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class AggregateViewSet(TenantScopedViewSet):
    queryset = Aggregate.objects.all()
    serializer_class = AggregateSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        from django.db.models import BigIntegerField
        from django.db.models.expressions import RawSQL

        # The IPv4 address space covered by prefixes inside the aggregate,
        # summed in SQL once per page - the property walked every prefix in
        # the tenant per row (#181). Covered is the union (#381): the same
        # network in several VRFs counts once, and a prefix inside another
        # one adds nothing - only the outermost distinct networks are summed.
        # Every test is on the bare ``cidr::inet``, the GiST index's expression
        # (#484); ``>>`` reads only the container's network bits, so it needs
        # no network() around the stored value.
        inside = (
            "FROM api_prefix {a} WHERE {a}.tenant_id = api_aggregate.tenant_id"
            " AND family({a}.cidr::inet) = 4"
            " AND {a}.cidr::inet <<= api_aggregate.prefix::inet"
        )
        qs = (
            super()
            .get_queryset()
            .select_related("rir")
            .prefetch_related(TAGS)
            .annotate(
                covered_n=RawSQL(
                    "(SELECT COALESCE(SUM(power(2, 32 - masklen(d.net))), 0)::bigint"
                    " FROM (SELECT DISTINCT network(p.cidr::inet) AS net "
                    + inside.format(a="p")
                    + ") d WHERE NOT EXISTS (SELECT 1 "
                    + inside.format(a="q")
                    + " AND q.cidr::inet >> d.net))",
                    (), output_field=BigIntegerField(),
                )
            )
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(prefix__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            rir = self.request.query_params.get("rir")
            if rir:
                qs = qs.filter(rir_id=rir)
        # Numeric address order (see PrefixViewSet) - the CharField `prefix`
        # otherwise sorts lexicographically.
        from django.db.models.expressions import RawSQL

        return qs.annotate(_net=RawSQL("prefix::inet", ())).order_by("_net")


# ─── ASNs ────────────────────────────────────────────────────────────────────
class ASNViewSet(TenantScopedViewSet):
    queryset = ASN.objects.all()
    serializer_class = ASNSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("rir")
            .prefetch_related(TAGS, "sites")
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
                if s.lstrip("asAS").isdecimal():
                    qs = qs | super().get_queryset().filter(
                        asn=int(s.lstrip("asAS"))
                    )
            rir = self.request.query_params.get("rir")
            if rir:
                qs = qs.filter(rir_id=rir)
            site = self.request.query_params.get("site")
            if site:
                qs = qs.filter(sites__id=site)
        return qs.distinct()


# ─── VLAN groups ─────────────────────────────────────────────────────────────
class VLANGroupViewSet(TenantScopedViewSet):
    queryset = VLANGroup.objects.all().order_by(NATURAL_NAME)
    serializer_class = VLANGroupSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return VLANGroupMiniSerializer
        return VLANGroupSerializer

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("site", "cluster")
            .annotate(vlan_count_annotated=_visible_n(self, "vlans"))
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            site = self.request.query_params.get("site")
            if site:
                qs = qs.filter(site_id=site)
            # VMs whose *cluster* sits at a site - they run there even when the
            # cluster's site was not applied to them (see Cluster.
            # apply_site_to_vms). Lets a site page show what it hosts.
            cluster_site = self.request.query_params.get("cluster_site")
            if cluster_site:
                qs = qs.filter(cluster__site_id=cluster_site)
        return qs.order_by(NATURAL_NAME)

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, VLANGroup)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.vlans.count()
        if n:
            return Response(
                {"detail": f"{n} VLAN{'s' if n != 1 else ''} belong to this "
                           "group - reassign or delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class SecretPSKViewSetMixin:
    """Moves a :class:`api.models.SecretBackedPSK` key in and out of the secret
    store around create/update/destroy, and reveals it through an audited
    action gated by the ``reveal`` verb (#68, #168). ``psk_object_label`` is
    what the change log calls the object; ``psk_field`` what the API calls
    the key (an FHRP group's is ``auth_key``, #383)."""

    psk_object_label = ""
    psk_field = "psk"
    rbac_action_map = {"reveal_psk": "reveal", "bulk_delete": "delete"}

    def _pop_psk(self, serializer):
        """Take the PSK out of the validated data before the row is saved -
        the model has no column for it, only a reference."""
        return serializer.validated_data.pop("psk", "")

    def _apply_psk(self, obj, value) -> None:
        self._apply_key(obj, value, "psk", self.psk_field)

    def _apply_key(self, obj, value, name, field) -> None:
        """None clears; a value stores; blank leaves the stored key alone."""
        from monitoring.secret_store import SecretStoreError

        if value == "":
            return
        try:
            if value is None:
                getattr(obj, f"clear_{name}")()
            else:
                getattr(obj, f"store_{name}")(value)
        except SecretStoreError as exc:
            raise ValidationError({field: str(exc)}) from exc
        obj.save(update_fields=[f"{name}_secret_path", f"{name}_secret_provider"])

    def perform_create(self, serializer):
        from django.db import transaction

        value = self._pop_psk(serializer)
        with transaction.atomic():
            super().perform_create(serializer)
            self._apply_psk(serializer.instance, value)

    def perform_update(self, serializer):
        from django.db import transaction

        value = self._pop_psk(serializer)
        with transaction.atomic():
            super().perform_update(serializer)
            self._apply_psk(serializer.instance, value)

    @action(detail=True, methods=["post"], url_path="reveal-psk")
    def reveal_psk(self, request, pk=None):
        """Return the PSK. Requires the ``reveal`` verb (type and row gates),
        is audited, and fails closed when no secret store is enabled."""
        return self._reveal_key("psk", self.psk_field)

    def _reveal_key(self, name, field):
        from auth_api.prove import require_reader
        from monitoring.secret_store import SecretStoreDisabled, SecretStoreError

        require_reader(self.request)
        obj = self.get_object()
        try:
            value = getattr(obj, f"resolve_{name}")()
        except (SecretStoreDisabled, SecretStoreError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        self._audit_reveal(obj, field)
        return Response({name: value})

    def _audit_reveal(self, obj, field=None):
        """Revealing writes no model change, so nothing else would log it -
        same trail the device-credential reveal leaves."""
        from audit import events
        from audit.models import ChangeAction
        from auth_api.prove import reader

        events.record(obj, ChangeAction.REVEAL,
                      {"revealed": field or self.psk_field, **reader(self.request)},
                      user=self.request.user, label=self.psk_object_label)


# ─── FHRP groups ─────────────────────────────────────────────────────────────
class FHRPGroupViewSet(SecretPSKViewSetMixin, TenantScopedViewSet):
    """FHRP groups. The authentication key (#383) is write-only and lives in
    the secret store; the mixin moves it and reveals it under audit."""

    psk_object_label = "FHRP group"
    psk_field = "auth_key"
    queryset = FHRPGroup.objects.all()
    serializer_class = FHRPGroupSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("virtual_ip")
            .prefetch_related(
                TAGS,
                "assignments__interface__device",
                "assignments__vm_interface__vm",
            )
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
                if s.isdecimal():
                    qs = qs | super().get_queryset().filter(group_id=int(s))
            proto = self.request.query_params.get("protocol")
            if proto:
                qs = qs.filter(protocol=proto)
        return qs.distinct()


class FHRPGroupAssignmentViewSet(TenantScopedViewSet):
    """Bind/unbind interfaces to an FHRP group. Tenant is reached through the
    group (no direct tenant FK on the assignment)."""

    queryset = FHRPGroupAssignment.objects.all()
    serializer_class = FHRPGroupAssignmentSerializer
    pagination_class = StandardPagination
    tenant_field = "fhrp_group__tenant"

    def perform_create(self, serializer):
        # Group carries the tenant; just save.
        serializer.save()

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("interface__device", "vm_interface__vm", "fhrp_group")
        )
        if self.request:
            g = self.request.query_params.get("fhrp_group")
            if g:
                qs = qs.filter(fhrp_group_id=g)
        return qs


# ─── Contacts ────────────────────────────────────────────────────────────────
class _ContactCatalogViewSet(TenantScopedViewSet):
    """Shared slug-catalog handling for ContactGroup / ContactRole."""

    pagination_class = StandardPagination
    model = None
    picker_serializer = None

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return self.picker_serializer
        return self.serializer_class

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by(NATURAL_NAME)

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, self.model)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()


class ContactGroupViewSet(_ContactCatalogViewSet):
    queryset = ContactGroup.objects.all().order_by(NATURAL_NAME)
    serializer_class = ContactGroupSerializer
    picker_serializer = ContactGroupMiniSerializer
    model = ContactGroup

    def get_queryset(self):
        qs = super().get_queryset().select_related("parent").annotate(
            contact_count_annotated=_visible_n(self, "contacts"),
            child_count_annotated=_visible_n(self, "children"),
        )
        # "Groups nested directly under this one" - the group detail page's
        # Child groups tab. Applied after the tenant scoping above, so a
        # foreign parent id narrows to nothing rather than widening the set.
        if self.request:
            parent = self.request.query_params.get("parent")
            if parent:
                qs = qs.filter(parent_id=parent)
        return qs

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.contacts.count()
        if n:
            return Response(
                {"detail": f"{n} contact{'s' if n != 1 else ''} belong to this "
                           "group - reassign or delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class ContactRoleViewSet(_ContactCatalogViewSet):
    queryset = ContactRole.objects.all().order_by(NATURAL_NAME)
    serializer_class = ContactRoleSerializer
    picker_serializer = ContactRoleMiniSerializer
    model = ContactRole

    def get_queryset(self):
        return super().get_queryset().annotate(
            assignment_count_annotated=_visible_n(self, "assignments")
        )

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.assignments.count()
        if n:
            return Response(
                {"detail": f"{n} assignment{'s' if n != 1 else ''} use this "
                           "role - reassign them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class ContactViewSet(TenantScopedViewSet):
    queryset = Contact.objects.all().order_by(NATURAL_NAME)
    serializer_class = ContactSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return ContactMiniSerializer
        return ContactSerializer

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("group", "user__profile")
            .prefetch_related(TAGS)
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = (
                    qs.filter(name__icontains=s)
                    | qs.filter(title__icontains=s)
                    | qs.filter(email__icontains=s)
                ) | qs.filter(cf_text_q(qs.model, s))
            group = self.request.query_params.get("group")
            if group:
                qs = qs.filter(group_id=group)
        return qs.annotate(assignment_count_annotated=_visible_n(self, "assignments"))


class ContactAssignmentViewSet(TenantScopedViewSet):
    """Attach/detach contacts to any object. Filter by ``object_type`` +
    ``object_id`` to fetch the contacts on one object's detail page."""

    queryset = ContactAssignment.objects.all()
    serializer_class = ContactAssignmentSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("contact__user__profile", "role")
        )
        if self.request:
            ot = self.request.query_params.get("object_type")
            oid = self.request.query_params.get("object_id")
            if ot:
                qs = qs.filter(object_type=ot)
            if oid:
                qs = qs.filter(object_id=oid)
            contact = self.request.query_params.get("contact")
            if contact:
                qs = qs.filter(contact_id=contact)
            # "What uses this role" - the contact-role detail page's
            # Assignments tab. Applied after the tenant filter above, so it
            # narrows an already-authorised set rather than widening one.
            role = self.request.query_params.get("role")
            if role:
                qs = qs.filter(role_id=role)
        # Only assignments on objects the caller may view, row- and
        # site-scoped whatever the separation setting.
        from audit.api import scope_generic_links

        return scope_generic_links(self.request, qs)

    def _check_target(self, serializer):
        """The generic (object_type, object_id) target must belong to the
        active tenant - otherwise a tenant could attach a contact to another
        tenant's object (issue #59 cross-tenant reference)."""
        from django.apps import apps

        ot = serializer.validated_data.get("object_type") or (
            serializer.instance.object_type if serializer.instance else None
        )
        oid = serializer.validated_data.get("object_id") or (
            serializer.instance.object_id if serializer.instance else None
        )
        if not ot or not oid:
            return
        tenant = self._tenant_or_403()
        if ot == "core.tenant":
            if str(oid) != str(tenant.id):
                raise ValidationError({"object_id": "Not found in this tenant."})
            return
        try:
            model = apps.get_model(*ot.split("."))
        except (LookupError, ValueError):
            raise ValidationError({"object_type": "Unknown object type."})
        if not model.objects.filter(pk=oid, tenant=tenant).exists():
            raise ValidationError({"object_id": "Not found in this tenant."})
        from audit.api import _can_view_object

        if not _can_view_object(self.request, ot, str(oid)):
            raise PermissionDenied("You can't assign a contact to an object you can't view.")

    def _check_current_target(self, instance):
        from audit.api import _can_view_object

        if not _can_view_object(self.request, instance.object_type, str(instance.object_id)):
            raise NotFound("Not found.")

    def _contact_for_person(self, serializer):
        """Swap a ``user_id`` for that person's linked contact, made or
        reused here so attaching a person is one request. The person must be
        an active member of this tenant, the caller may pick people as
        ``/api/people/`` allows, and making a contact needs the right to add
        one. Runs inside the create/update transaction, so a refused
        assignment leaves no contact behind."""
        uid = serializer.validated_data.pop("user_id", None)
        if uid is None:
            return
        from .contact_people import picked_contact

        serializer.validated_data["contact"] = picked_contact(
            self.request.user, self._tenant_or_403(), uid)

    def perform_create(self, serializer):
        self._check_target(serializer)
        self._contact_for_person(serializer)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        self._check_current_target(serializer.instance)
        self._check_target(serializer)
        self._contact_for_person(serializer)
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        self._check_current_target(instance)
        super().perform_destroy(instance)


# ─── Circuits ────────────────────────────────────────────────────────────────
class ProviderViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    rbac_action_map = {"bulk_delete": "delete"}
    queryset = Provider.objects.all().order_by(NATURAL_NAME)
    serializer_class = ProviderSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return ProviderMiniSerializer
        return ProviderSerializer

    def get_queryset(self):
        # Two reverse joins in one query - distinct on each, or every circuit
        # would be counted once per network and vice versa.
        qs = super().get_queryset().select_related(
            "account_manager__user__profile"
        ).prefetch_related(TAGS).annotate(
            circuit_count_annotated=_visible_n(self, "circuits"),
            network_count_annotated=_visible_n(self, "networks"),
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = (
                    qs.filter(name__icontains=s)
                    | qs.filter(account__icontains=s)
                    | qs.filter(noc_email__icontains=s)
                ) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by(NATURAL_NAME)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.circuits.count()
        if n:
            return Response(
                {"detail": f"{n} circuit{'s' if n != 1 else ''} belong to this "
                           "provider - delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    def bulk_blocker(self, obj):
        n = obj.circuits.count()
        return f"In use: {n} circuit{'s' if n != 1 else ''}." if n else None


class CircuitTypeViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    rbac_action_map = {"bulk_delete": "delete"}
    queryset = CircuitType.objects.all().order_by(NATURAL_NAME)
    serializer_class = CircuitTypeSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return CircuitTypeMiniSerializer
        return CircuitTypeSerializer

    def get_queryset(self):
        qs = super().get_queryset().annotate(
            circuit_count_annotated=_visible_n(self, "circuits")
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by(NATURAL_NAME)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.circuits.count()
        if n:
            return Response(
                {"detail": f"{n} circuit{'s' if n != 1 else ''} use this type - "
                           "reassign them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    def bulk_blocker(self, obj):
        n = obj.circuits.count()
        return f"In use: {n} circuit{'s' if n != 1 else ''}." if n else None


class CircuitViewSet(TableListMixin, SafeBulkDeleteMixin, TenantScopedViewSet):
    rbac_action_map = {"bulk_delete": "delete"}
    queryset = Circuit.objects.all().order_by(natural("cid"))
    serializer_class = CircuitSerializer
    pagination_class = StandardPagination
    # Server paging, sorting and facets for the list page (#549).
    table_spec = list_specs.CIRCUIT_TABLE

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("provider", "type", "status")
            .prefetch_related(
                TAGS, "terminations__site", "terminations__provider_network",
                # Each end reports the cable landing on it (#118).
                "terminations__circuit", "terminations__terminations__cable__status",
            )
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(cid__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            for param, field in (
                ("provider", "provider_id"),
                ("type", "type_id"),
                ("status", "status"),
            ):
                val = self.request.query_params.get(param)
                if val:
                    qs = qs.filter(**{field: val})
            # Circuits terminating at a given site / provider network - powers
            # the site and provider-network detail pages' Circuits tabs.
            # distinct() because a circuit with both ends on the same object
            # would otherwise appear twice.
            site = self.request.query_params.get("site")
            if site:
                qs = qs.filter(terminations__site_id=site).distinct()
            pnet = self.request.query_params.get("provider_network")
            if pnet:
                qs = qs.filter(terminations__provider_network_id=pnet).distinct()
        return qs


class ProviderNetworkViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    rbac_action_map = {"bulk_delete": "delete"}
    queryset = (
        ProviderNetwork.objects.select_related("provider")
        .prefetch_related(TAGS).order_by(NATURAL_NAME)
    )
    serializer_class = ProviderNetworkSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(service_id__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            provider = self.request.query_params.get("provider")
            if provider:
                qs = qs.filter(provider_id=provider)
        # The Circuits tab's count: the circuits the reader may view that
        # terminate here (#438).
        return qs.annotate(
            circuit_count_annotated=path_count_expr(
                self.request, Circuit, "terminations__provider_network"
            )
        )


class CircuitTerminationViewSet(TenantScopedViewSet):
    """A/Z ends of circuits - no direct tenant FK; scoped via circuit.tenant.
    Filter with ?circuit=."""

    queryset = (
        CircuitTermination.objects
        .select_related("circuit", "site", "provider_network", "vm_interface__vm")
        .prefetch_related("terminations__cable__status")
        .order_by("term_side")
    )
    serializer_class = CircuitTerminationSerializer
    pagination_class = StandardPagination
    tenant_field = None

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(circuit__tenant=tenant)
        if self.request:
            circuit = self.request.query_params.get("circuit")
            if circuit:
                qs = qs.filter(circuit_id=circuit)
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        circuit = serializer.validated_data.get("circuit") or (
            serializer.instance.circuit if serializer.instance else None
        )
        if circuit is None or circuit.tenant_id != tenant.id:
            raise ValidationError(
                {"circuit_id": "Pick a circuit in the current tenant."}
            )
        vmi = serializer.validated_data.get("vm_interface")
        if vmi is not None and vmi.vm.tenant_id != tenant.id:
            raise ValidationError(
                {"vm_interface_id": "Pick a VM interface in the current tenant."}
            )
        if vmi is not None:
            taken = CircuitTermination.objects.filter(vm_interface=vmi)
            if serializer.instance is not None:
                taken = taken.exclude(pk=serializer.instance.pk)
            other = taken.select_related("circuit").first()
            if other is not None:
                raise ValidationError({
                    "vm_interface_id": f"{vmi.name} already terminates "
                                       f"{other.circuit.cid} side {other.term_side}."
                })
        side = serializer.validated_data.get("term_side") or (
            serializer.instance.term_side if serializer.instance else ""
        )
        clash = CircuitTermination.objects.filter(circuit=circuit, term_side=side)
        if serializer.instance is not None:
            clash = clash.exclude(pk=serializer.instance.pk)
        if clash.exists():
            raise ValidationError(
                {"term_side": f"This circuit already has a {side} termination."}
            )

    def perform_create(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()


# ─── Power ───────────────────────────────────────────────────────────────────
class PowerPanelViewSet(SafeBulkDeleteMixin, ComponentBulkMixin, TenantScopedViewSet):
    """Bulk edit sets site, location and tags; bulk delete keeps a panel that
    still has feeds, unless ``with_feeds`` takes them along too (#313).
    Filter with ``?site=``, ``?location=`` and ``?ups=`` (a device)."""

    rbac_action_map = {"bulk_delete": "delete", "bulk_update": "change"}
    queryset = PowerPanel.objects.all().order_by(NATURAL_NAME)
    serializer_class = PowerPanelSerializer
    pagination_class = StandardPagination
    # A location outside a row's site is refused row by row by the
    # serializer's validate(), as a PATCH would be.
    bulk_fk_fields = {"site_id": Site, "location_id": Location}
    bulk_tags = True
    # Rename and clone are the component tables' own; a panel has neither.
    bulk_rename = None
    bulk_clone = None

    def check_bulk_rows(self, rows, updates):
        from .power_bulk import names_free_after_move

        if "site_id" in updates:
            names_free_after_move(rows, "site_id", updates["site_id"], "site_id")

    def _with_feeds(self) -> bool:
        data = getattr(self.request, "data", None)
        return self.action == "bulk_delete" and isinstance(data, dict) and \
            bool(data.get("with_feeds"))

    def _deletable_feed_counts(self) -> dict:
        """``{panel id: feeds of it the caller may delete}`` for the panels
        of this bulk delete - the feed grant's rows, not the panel's."""
        if not hasattr(self, "_feed_counts"):
            from auth_api import rbac

            tenant = _get_active_tenant(self.request)
            feeds = rbac.restrict_queryset(
                PowerFeed.objects.filter(
                    tenant=tenant, power_panel_id__in=bulk_ids(self.request, MAX_IDS)
                ),
                self.request.user, tenant, "powerfeed", "delete",
            )
            self._feed_counts = dict(
                feeds.values("power_panel_id").annotate(n=Count("pk"))
                .values_list("power_panel_id", "n")
            )
        return self._feed_counts

    def bulk_blocker(self, obj):
        n = getattr(obj, "feed_count_annotated", None)
        if n is None:
            n = obj.power_feeds.count()
        if not n:
            return None
        feeds = f"{n} power feed{'s' if n != 1 else ''}"
        if not self._with_feeds():
            return f"In use: {feeds}."
        if self._deletable_feed_counts().get(obj.pk, 0) < n:
            return f"In use: {feeds}, not all of them yours to delete."
        return None

    def bulk_collector(self):
        from .power_bulk import FeedsFirstCollector

        return FeedsFirstCollector() if self._with_feeds() else super().bulk_collector()

    def bulk_collect_into(self, collector, rows):
        if self._with_feeds():
            feeds = list(PowerFeed.objects.filter(power_panel__in=rows))
            if feeds:
                collector.collect(feeds)
        collector.collect(rows)

    def bulk_notes(self, rows):
        from .power_bulk import cabled_feed_notes

        if not self._with_feeds():
            return []
        return cabled_feed_notes(PowerFeed.objects.filter(power_panel__in=rows))

    def bulk_destroy(self, rows):
        # The feeds first, each with its own change-log entry, then the panels.
        if self._with_feeds():
            feeds = list(PowerFeed.objects.filter(power_panel__in=rows))
            if feeds:
                self.delete_together(feeds)
        self.delete_together(rows)

    def perform_destroy(self, instance):
        # Only a bulk delete with ``with_feeds`` gets here with feeds left: a
        # single delete refuses such a panel first (see destroy).
        if self._with_feeds():
            PowerFeed.objects.filter(power_panel=instance).delete()
        super().perform_destroy(instance)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return PowerPanelMiniSerializer
        return PowerPanelSerializer

    def get_queryset(self):
        qs = super().get_queryset().select_related("site", "location", "ups").prefetch_related(
            TAGS
        ).annotate(feed_count_annotated=Count("power_feeds"))
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            site = self.request.query_params.get("site")
            if site:
                qs = qs.filter(site_id=site)
            location = self.request.query_params.get("location")
            if location:
                qs = qs.filter(location_id=location)
            ups = self.request.query_params.get("ups")
            if ups:
                qs = qs.filter(ups_id=ups)
        return qs.order_by(NATURAL_NAME)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.power_feeds.count()
        if n:
            return Response(
                {"detail": f"{n} feed{'s' if n != 1 else ''} draw from this "
                           "panel - delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"])
    def affected(self, request, pk=None):
        """The racks and devices downstream (#434), each with the impact
        level work here would have, and ``impacts`` ready for a maintenance
        event (api.feed_impact). Read-only."""
        from .feed_impact import affected

        obj = self.get_object()
        return Response(affected(
            request.user, _get_active_tenant(request), obj, PowerFeed.objects.filter(power_panel=obj)
        ))


class PowerFeedViewSet(SafeBulkDeleteMixin, ComponentBulkMixin, TenantScopedViewSet):
    """Bulk edit and a bulk delete that names the feeds still cabled (#313)."""

    rbac_action_map = {"bulk_delete": "delete", "bulk_update": "change"}
    queryset = PowerFeed.objects.all().order_by(NATURAL_NAME)
    serializer_class = PowerFeedSerializer
    pagination_class = StandardPagination
    bulk_str_fields = ("type", "supply", "phase", "side")
    bulk_int_fields = ("voltage", "amperage", "max_utilization")
    bulk_fk_fields = {"status_id": Status, "power_panel_id": PowerPanel, "rack_id": Rack}
    bulk_tags = True
    # Rename and clone are the component tables' own; a feed has neither.
    bulk_rename = None
    bulk_clone = None

    def check_bulk_rows(self, rows, updates):
        from .power_bulk import names_free_after_move

        if "power_panel_id" in updates:
            names_free_after_move(
                rows, "power_panel_id", updates["power_panel_id"], "power_panel_id"
            )

    def bulk_notes(self, rows):
        from .power_bulk import cabled_feed_notes

        return cabled_feed_notes(PowerFeed.objects.filter(pk__in=[r.pk for r in rows]))

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("power_panel", "rack", "status")
            .prefetch_related(TAGS)
            # The Terminations tab's count: distinct cables among the feed's
            # terminations, annotated so the list stays one query.
            .annotate(
                cable_count_annotated=Count("terminations__cable", distinct=True)
            )
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            for param, field in (
                ("power_panel", "power_panel_id"),
                ("rack", "rack_id"),
                ("status", "status"),
                ("side", "side"),
            ):
                val = self.request.query_params.get(param)
                if val:
                    qs = qs.filter(**{field: val})
        return qs

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"])
    def affected(self, request, pk=None):
        """The racks and devices downstream (#434), each with the impact
        level work here would have, and ``impacts`` ready for a maintenance
        event (api.feed_impact). Read-only."""
        from .feed_impact import affected

        obj = self.get_object()
        return Response(affected(
            request.user, _get_active_tenant(request), obj, PowerFeed.objects.filter(pk=obj.pk)
        ))


# ─── Cooling ─────────────────────────────────────────────────────────────────
_COOLING_SOURCE_FILTERS = [
    OpenApiParameter("search", str, description="Name or custom-field text."),
    OpenApiParameter("site", str, description="Site id."),
    OpenApiParameter("location", str, description="Location id."),
    OpenApiParameter("type", str, description="Unit type, e.g. `crah`."),
    OpenApiParameter("status", str, description="Status id."),
    OpenApiParameter("rack", str, description="Sources with a feed to this rack."),
    OpenApiParameter("picker", str, description="`1`: id and name only."),
]
_COOLING_FEED_FILTERS = [
    OpenApiParameter("search", str, description="Name or custom-field text."),
    OpenApiParameter("source", str, description="Cooling source id."),
    OpenApiParameter("site", str, description="The source's site id."),
    OpenApiParameter("rack", str, description="Rack id."),
    OpenApiParameter("type", str, description="`primary` or `redundant`."),
    OpenApiParameter("status", str, description="Status id."),
]


@extend_schema_view(list=extend_schema(tags=["cooling-sources"],
                                       parameters=_COOLING_SOURCE_FILTERS))
@extend_schema(tags=["cooling-sources"])
class CoolingSourceViewSet(SafeBulkDeleteMixin, ComponentBulkMixin, TenantScopedViewSet):
    """Cooling units and plant (#434), shaped like ``PowerPanelViewSet``: bulk
    edit sets site, location, type, fluid, status and tags; a source with
    feeds is a 409 to delete, and bulk delete keeps it unless ``with_feeds``
    takes them along."""

    rbac_action_map = {"bulk_delete": "delete", "bulk_update": "change"}
    queryset = CoolingSource.objects.all().order_by(NATURAL_NAME)
    serializer_class = CoolingSourceSerializer
    pagination_class = StandardPagination
    bulk_str_fields = ("type", "fluid", "redundancy_group")
    bulk_int_fields = ("rated_capacity_w",)
    bulk_fk_fields = {"site_id": Site, "location_id": Location, "status_id": Status}
    bulk_tags = True
    bulk_rename = None
    bulk_clone = None

    def check_bulk_rows(self, rows, updates):
        from .power_bulk import names_free_after_move

        if "site_id" in updates:
            names_free_after_move(rows, "site_id", updates["site_id"], "site_id")

    def _with_feeds(self) -> bool:
        data = getattr(self.request, "data", None)
        return self.action == "bulk_delete" and isinstance(data, dict) and \
            bool(data.get("with_feeds"))

    def _deletable_feed_counts(self) -> dict:
        """``{source id: feeds of it the caller may delete}``."""
        if not hasattr(self, "_feed_counts"):
            from auth_api import rbac

            tenant = _get_active_tenant(self.request)
            feeds = rbac.restrict_queryset(
                CoolingFeed.objects.filter(
                    tenant=tenant, source_id__in=bulk_ids(self.request, MAX_IDS)
                ),
                self.request.user, tenant, "coolingfeed", "delete",
            )
            self._feed_counts = dict(
                feeds.values("source_id").annotate(n=Count("pk"))
                .values_list("source_id", "n")
            )
        return self._feed_counts

    def bulk_blocker(self, obj):
        n = getattr(obj, "feed_count_annotated", None)
        if n is None:
            n = obj.cooling_feeds.count()
        if not n:
            return None
        feeds = f"{n} cooling feed{'s' if n != 1 else ''}"
        if not self._with_feeds():
            return f"In use: {feeds}."
        if self._deletable_feed_counts().get(obj.pk, 0) < n:
            return f"In use: {feeds}, not all of them yours to delete."
        return None

    def bulk_collector(self):
        from .power_bulk import FeedsFirstCollector

        if self._with_feeds():
            return FeedsFirstCollector(feed_model=CoolingFeed)
        return super().bulk_collector()

    def bulk_collect_into(self, collector, rows):
        if self._with_feeds():
            feeds = list(CoolingFeed.objects.filter(source__in=rows))
            if feeds:
                collector.collect(feeds)
        collector.collect(rows)

    def bulk_destroy(self, rows):
        if self._with_feeds():
            feeds = list(CoolingFeed.objects.filter(source__in=rows))
            if feeds:
                self.delete_together(feeds)
        self.delete_together(rows)

    def perform_destroy(self, instance):
        if self._with_feeds():
            CoolingFeed.objects.filter(source=instance).delete()
        super().perform_destroy(instance)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return CoolingSourceMiniSerializer
        return CoolingSourceSerializer

    def get_queryset(self):
        qs = (
            super().get_queryset()
            .select_related("site", "location", "status", "device")
            .prefetch_related(
                TAGS, "cooling_feeds__rack__cooling_feeds",
                capacity.racked_devices_prefetch("cooling_feeds__rack__"),
            )
            .annotate(feed_count_annotated=Count("cooling_feeds", distinct=True))
        )
        if self.request:
            p = self.request.query_params
            s = p.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            for param, field in (
                ("site", "site_id"),
                ("location", "location_id"),
                ("type", "type"),
                ("status", "status"),
            ):
                val = p.get(param)
                if val:
                    qs = qs.filter(**{field: val})
            rack = p.get("rack")
            if rack:
                qs = qs.filter(cooling_feeds__rack_id=rack).distinct()
        return qs.order_by(NATURAL_NAME)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.cooling_feeds.count()
        if n:
            return Response(
                {"detail": f"{n} feed{'s' if n != 1 else ''} run from this "
                           "source - delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"])
    def affected(self, request, pk=None):
        """The racks and devices downstream (#434), each with the impact
        level work here would have, and ``impacts`` ready for a maintenance
        event (api.feed_impact). Read-only."""
        from .feed_impact import affected

        obj = self.get_object()
        return Response(affected(
            request.user, _get_active_tenant(request), obj, CoolingFeed.objects.filter(source=obj)
        ))


@extend_schema_view(list=extend_schema(tags=["cooling-sources"],
                                       parameters=_COOLING_FEED_FILTERS))
@extend_schema(tags=["cooling-sources"])
class CoolingFeedViewSet(SafeBulkDeleteMixin, ComponentBulkMixin, TenantScopedViewSet):
    """Cooling loops from a source to a rack (#434), shaped like
    ``PowerFeedViewSet``. ``?picker=1`` returns id, name and source."""

    rbac_action_map = {"bulk_delete": "delete", "bulk_update": "change"}
    queryset = CoolingFeed.objects.all().order_by(NATURAL_NAME)
    serializer_class = CoolingFeedSerializer
    pagination_class = StandardPagination
    bulk_str_fields = ("type", "connector")
    bulk_int_fields = ("rated_capacity_w", "max_utilization")
    bulk_fk_fields = {"status_id": Status, "source_id": CoolingSource, "rack_id": Rack}
    bulk_tags = True
    bulk_rename = None
    bulk_clone = None

    def check_bulk_rows(self, rows, updates):
        from .power_bulk import names_free_after_move

        if "source_id" in updates:
            names_free_after_move(rows, "source_id", updates["source_id"], "source_id")

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return CoolingFeedMiniSerializer
        return CoolingFeedSerializer

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("source__site", "rack", "status")
            .prefetch_related(
                TAGS, "rack__cooling_feeds", capacity.racked_devices_prefetch("rack__"),
                "intakes",
            )
        )
        if self.request:
            p = self.request.query_params
            s = p.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            for param, field in (
                ("source", "source_id"),
                ("site", "source__site_id"),
                ("rack", "rack_id"),
                ("type", "type"),
                ("status", "status"),
            ):
                val = p.get(param)
                if val:
                    qs = qs.filter(**{field: val})
        return qs

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"])
    def affected(self, request, pk=None):
        """The racks and devices downstream (#434), each with the impact
        level work here would have, and ``impacts`` ready for a maintenance
        event (api.feed_impact). Read-only."""
        from .feed_impact import affected

        obj = self.get_object()
        return Response(affected(
            request.user, _get_active_tenant(request), obj, CoolingFeed.objects.filter(pk=obj.pk)
        ))


# ─── Wireless ────────────────────────────────────────────────────────────────
class WirelessLANGroupViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    rbac_action_map = {"bulk_delete": "delete"}
    queryset = WirelessLANGroup.objects.all().order_by(NATURAL_NAME)
    serializer_class = WirelessLANGroupSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return WirelessLANGroupMiniSerializer
        return WirelessLANGroupSerializer

    def get_queryset(self):
        qs = super().get_queryset().annotate(
            wlan_count_annotated=_visible_n(self, "wireless_lans")
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by(NATURAL_NAME)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.wireless_lans.count()
        if n:
            return Response(
                {"detail": f"{n} wireless LAN{'s' if n != 1 else ''} use this "
                           "group - reassign them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    def bulk_blocker(self, obj):
        n = obj.wireless_lans.count()
        return f"In use: {n} wireless LAN{'s' if n != 1 else ''}." if n else None


class WirelessLANViewSet(SafeBulkDeleteMixin, SecretPSKViewSetMixin, TenantScopedViewSet):
    """SSIDs. The PSK (#68) is write-only and lives in the deployment's secret
    store - the mixin moves it in and out, never through a read."""

    psk_object_label = "Wireless LAN"

    queryset = WirelessLAN.objects.all().order_by(natural("ssid"))
    serializer_class = WirelessLANSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("group", "vlan", "status")
            .prefetch_related(TAGS)
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(ssid__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            for param, field in (
                ("group", "group_id"),
                ("status", "status"),
                ("vlan", "vlan_id"),
            ):
                val = self.request.query_params.get(param)
                if val:
                    qs = qs.filter(**{field: val})
        return qs

    def bulk_destroy(self, rows):
        # Each key leaves the secret store with its record (post_delete,
        # monitoring.secret_refs).
        self.delete_together(rows)


# ─── VPN ─────────────────────────────────────────────────────────────────────
class TunnelGroupViewSet(TenantScopedViewSet):
    queryset = TunnelGroup.objects.all().order_by(NATURAL_NAME)
    serializer_class = TunnelGroupSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return TunnelGroupMiniSerializer
        return TunnelGroupSerializer

    def get_queryset(self):
        qs = super().get_queryset().annotate(
            tunnel_count_annotated=_visible_n(self, "tunnels")
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by(NATURAL_NAME)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.tunnels.count()
        if n:
            return Response(
                {"detail": f"{n} tunnel{'s' if n != 1 else ''} use this group - "
                           "reassign them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class IPSecProfileViewSet(
    NamesUnknownFieldsMixin, SecretPSKViewSetMixin, TenantScopedViewSet
):
    """Crypto profiles. The pre-shared key (#168) and the post-quantum one
    (#583) are write-only and live in the secret store; the mixin moves them
    and reveals them under audit."""

    psk_object_label = "IPsec profile"
    rbac_action_map = {
        **SecretPSKViewSetMixin.rbac_action_map,
        "reveal_ppk": "reveal", "key_exchanges": "view",
    }
    queryset = IPSecProfile.objects.all().order_by(NATURAL_NAME)
    serializer_class = IPSecProfileSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return IPSecProfileMiniSerializer
        return IPSecProfileSerializer

    def get_queryset(self):
        qs = super().get_queryset().annotate(
            tunnel_count_annotated=_visible_n(self, "tunnels")
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by(NATURAL_NAME)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.tunnels.count()
        if n:
            return Response(
                {"detail": f"{n} tunnel{'s' if n != 1 else ''} use this profile "
                           "- reassign them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    def perform_create(self, serializer):
        value = serializer.validated_data.pop("ppk", "")
        with transaction.atomic():
            super().perform_create(serializer)
            self._apply_key(serializer.instance, value, "ppk", "ppk")

    def perform_update(self, serializer):
        value = serializer.validated_data.pop("ppk", "")
        with transaction.atomic():
            super().perform_update(serializer)
            self._apply_key(serializer.instance, value, "ppk", "ppk")

    @extend_schema(request=None, responses={200: inline_serializer(
        "IPSecProfilePPK", {"ppk": serializers.CharField()})})
    @action(detail=True, methods=["post"], url_path="reveal-ppk")
    def reveal_ppk(self, request, pk=None):
        """Return the post-quantum pre-shared key, under the same rules as
        the PSK: the ``reveal`` verb, an audit entry, a configured store."""
        return self._reveal_key("ppk", "ppk")

    @extend_schema(responses={200: inline_serializer(
        "KeyExchangeMethod", {
            "number": serializers.IntegerField(),
            "name": serializers.CharField(),
            "label": serializers.CharField(),
            "judgement": serializers.ChoiceField(
                choices=["weak", "fine", "quantum_safe"]),
            "additional": serializers.CharField(
                help_text="Its name in additional_key_exchanges; empty when it can't go there."),
        }, many=True)}, filters=False)
    @action(detail=False, methods=["get"], url_path="key-exchanges", pagination_class=None)
    def key_exchanges(self, request):
        """The key exchange groups a profile can name, from the one list in
        ``api.key_exchange``."""
        return Response([
            {"number": m.number, "name": m.name, "label": m.label,
             "judgement": m.judgement, "additional": m.key}
            for m in key_exchange.METHODS
        ])


class TunnelViewSet(TenantScopedViewSet):
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}
    queryset = Tunnel.objects.all().order_by(NATURAL_NAME)
    serializer_class = TunnelSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        # Every end with what it serializes, its outside address cut to the
        # caller's IP view scope - a flat page, not one query per tunnel.
        ends = TunnelTermination.objects.select_related(
            "interface__device", "vm_interface__vm"
        )
        qs = (
            super()
            .get_queryset()
            .select_related("group", "ipsec_profile", "status")
            .prefetch_related(
                TAGS,
                Prefetch("terminations", queryset=ends),
                # A lookup of its own, not one nested in `ends`: Django walks
                # a nested single-row to_attr prefetch twice, and the second
                # walk loads every end's address one by one.
                outside_ip_prefetch(
                    self.request, _get_active_tenant(self.request),
                    lookup="terminations__outside_ip",
                ),
            )
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            for param, field in (
                ("group", "group_id"),
                # "What uses this profile" - the IPSec profile detail page's
                # Tunnels tab. Applied after the tenant-scoped queryset, so it
                # only ever narrows an already-authorized set.
                ("ipsec_profile", "ipsec_profile_id"),
                ("status", "status"),
                ("encapsulation", "encapsulation"),
            ):
                val = self.request.query_params.get(param)
                if val:
                    qs = qs.filter(**{field: val})
            safety = self.request.query_params.get("quantum_safety", "")
            wanted = {v.strip() for v in safety.split(",") if v.strip()}
            if wanted:
                offered = [*key_exchange.LABELS, key_exchange.NOT_SAFE]
                if not wanted <= set(offered):
                    raise ValidationError({"quantum_safety": f"Use one of {', '.join(offered)}."})
                qs = key_exchange.filter_tunnels(
                    qs, wanted,
                    IPSecProfile.objects.filter(tenant=_get_active_tenant(self.request)),
                )
            device = self.request.query_params.get("device")
            if device:
                qs = qs.filter(
                    terminations__interface__device_id=device
                ).distinct()
        return qs


class TunnelTerminationViewSet(TenantScopedViewSet):
    """Tunnel ends - no direct tenant FK; scoped via tunnel.tenant. Filter
    with ?tunnel=."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}

    queryset = (
        TunnelTermination.objects
        .select_related("tunnel", "interface__device", "vm_interface__vm")
        .order_by("created_at")
    )
    serializer_class = TunnelTerminationSerializer
    pagination_class = StandardPagination
    tenant_field = None

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(tunnel__tenant=tenant).prefetch_related(
            outside_ip_prefetch(self.request, tenant)
        )
        if self.request:
            tunnel = self.request.query_params.get("tunnel")
            if tunnel:
                qs = qs.filter(tunnel_id=tunnel)
            device = self.request.query_params.get("device")
            if device:
                qs = qs.filter(interface__device_id=device)
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        tunnel = serializer.validated_data.get("tunnel") or (
            serializer.instance.tunnel if serializer.instance else None
        )
        if tunnel is None or tunnel.tenant_id != tenant.id:
            raise ValidationError({"tunnel_id": "Pick a tunnel in the current tenant."})
        iface = serializer.validated_data.get("interface")
        if iface is not None and iface.device.tenant_id != tenant.id:
            raise ValidationError({"interface_id": "Pick an interface in the current tenant."})
        vmi = serializer.validated_data.get("vm_interface")
        if vmi is not None and vmi.vm.tenant_id != tenant.id:
            raise ValidationError({"vm_interface_id": "Pick a VM interface in the current tenant."})

    def perform_create(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()
        # The prefetched outside IP predates the save.
        forget_visible(serializer.instance)


class L2VPNViewSet(BulkEditMixin, TenantScopedViewSet):
    # The VRF is checked per row: only an EVPN overlay carries one.
    bulk_edit = BulkEditSpec(
        fields=("status_id", "vrf_id", "description"), custom_fields=True
    )
    queryset = (
        L2VPN.objects
        .select_related("status", "vrf")
        .prefetch_related(
            "import_targets", "export_targets", TAGS,
            "terminations__vlan", "terminations__interface__device",
            "terminations__vm_interface__vm",
        )
        .order_by(NATURAL_NAME)
    )
    serializer_class = L2VPNSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        # The ends the reader may view, as the nested list shows them (#448).
        qs = super().get_queryset().annotate(
            termination_count_annotated=_visible_n(self, "terminations")
        )
        if self.request:
            search = self.request.query_params.get("search", "").strip()
            if search:
                qs = (qs.filter(name__icontains=search)
                      | qs.filter(slug__icontains=search)
                      | qs.filter(description__icontains=search)) | qs.filter(cf_text_q(qs.model, search))
            t = self.request.query_params.get("type")
            if t:
                qs = qs.filter(type=t)
            # A device's Add-VNI picker: the overlays a VTEP can carry.
            if self.request.query_params.get("vxlan") in ("1", "true"):
                qs = qs.filter(type__in=L2VPN.VXLAN_TYPES)
            v = self.request.query_params.get("vrf")
            if v:
                qs = qs.filter(vrf_id=v)
            vl = self.request.query_params.get("vlan")
            if vl:
                qs = qs.filter(terminations__vlan_id=vl)
        return qs.annotate(vtep_count_annotated=_visible_n(self, "vtep_memberships"))


class L2VPNTerminationViewSet(TenantScopedViewSet):
    """L2VPN attachments - no direct tenant FK; scoped via l2vpn.tenant.
    Filter with ?l2vpn=."""

    queryset = (
        L2VPNTermination.objects
        .select_related(
            "l2vpn", "vlan", "interface__device", "vm_interface__vm"
        )
        .order_by("created_at")
    )
    serializer_class = L2VPNTerminationSerializer
    pagination_class = StandardPagination
    tenant_field = None

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(l2vpn__tenant=tenant)
        if self.request:
            l2vpn = self.request.query_params.get("l2vpn")
            if l2vpn:
                qs = qs.filter(l2vpn_id=l2vpn)
        return restrict_for_view(self, qs)

    def _check(self, serializer):
        tenant = self._tenant_or_403()
        l2vpn = serializer.validated_data.get("l2vpn") or (
            serializer.instance.l2vpn if serializer.instance else None
        )
        if l2vpn is None or l2vpn.tenant_id != tenant.id:
            raise ValidationError({"l2vpn_id": "Pick an L2VPN in the current tenant."})
        iface = serializer.validated_data.get("interface")
        if iface is not None and iface.device.tenant_id != tenant.id:
            raise ValidationError({"interface_id": "Pick an interface in the current tenant."})
        vmi = serializer.validated_data.get("vm_interface")
        if vmi is not None and vmi.vm.tenant_id != tenant.id:
            raise ValidationError({"vm_interface_id": "Pick a VM interface in the current tenant."})

    def perform_create(self, serializer):
        self._check(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check(serializer)
        serializer.save()


class VirtualChassisViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    rbac_action_map = {"bulk_delete": "delete"}
    queryset = (
        VirtualChassis.objects
        .select_related("master", "master__primary_ip", "master__oob_ip")
        .prefetch_related(
            # In the order the serializer lists them, so it reads this
            # instead of querying each stack's members again (#444).
            Prefetch(
                "members",
                queryset=Device.objects.select_related("status").order_by(
                    "vc_position", "name"
                ),
            ),
            TAGS,
        )
        .order_by(NATURAL_NAME)
    )
    serializer_class = VirtualChassisSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            search = self.request.query_params.get("search", "").strip()
            if search:
                qs = (qs.filter(name__icontains=search)
                      | qs.filter(domain__icontains=search)
                      | qs.filter(description__icontains=search)) | qs.filter(cf_text_q(qs.model, search))
        return qs

    @action(detail=True, methods=["get"], url_path="spec-sheet")
    def spec_sheet(self, request, pk=None):
        """A printable PDF datasheet of the stack (#150): every member's
        elevation, the member table, and each member's interfaces."""
        from django.http import HttpResponse

        from .spec_sheets import render_spec_pdf, spec_filename

        obj = self.get_object()
        pdf = render_spec_pdf("vc", obj, request)
        disposition = "attachment" if request.query_params.get("download") else "inline"
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'{disposition}; filename="{spec_filename(obj)}"'
        return resp

    @action(detail=True, methods=["get"], url_path="port-utilization")
    def port_utilization(self, request, pk=None):
        """The device card's numbers, summed across every member of the
        stack - the same rules as ``/api/devices/<id>/port-utilization/``."""
        from core.effective_settings import port_count_virtual

        from .port_utilization import utilization_payload

        vc = self.get_object()
        return Response(utilization_payload(
            Device.objects.filter(virtual_chassis=vc),
            count_virtual=port_count_virtual(_get_active_tenant(request)),
        ))

    def bulk_released(self, obj):
        n = obj.members.count()
        return {"member devices": n} if n else {}

    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        """Domain, description and tags of several stacks at once (#252);
        name and master stay single-edit."""
        ids = bulk_ids(request)
        fields = request.data.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValidationError({"fields": "Provide at least one field to update."})
        updates = _bulk_field_updates(fields, ("domain", "description"))
        for key, value in updates.items():
            limit = VirtualChassis._meta.get_field(key).max_length
            if not isinstance(value, str) or len(value) > limit:
                raise ValidationError({key: f"Text of at most {limit} characters."})
        updates = clean_bulk_updates(self, updates).updates

        qs = self.get_queryset().filter(pk__in=ids)
        with transaction.atomic():
            rows = list(qs)
            self._check_bulk_local(rows, updates, fields.get("add_tag_ids"))
            updated = qs.update(**updates) if updates else qs.count()
            if updates:
                log_bulk_update(rows, updates)
            apply_and_log_bulk_tags(
                qs,
                fields.get("add_tag_ids") or [],
                fields.get("remove_tag_ids") or [],
                tenant=_get_active_tenant(self.request),
                request=self.request,
            )
        return Response({"updated": updated}, status=drf_status.HTTP_200_OK)

    def perform_destroy(self, instance):
        # Deleting a stack releases its members: they carry on standalone,
        # position and priority cleared, and each release is in that
        # device's change log (a queryset update sends no signals).
        released = {"virtual_chassis_id": None, "vc_position": None, "vc_priority": None}
        log_bulk_update(list(instance.members.all()), released)
        instance.members.update(**released)
        super().perform_destroy(instance)

    def bulk_destroy(self, rows):
        # As perform_destroy, for every stack's members in one update.
        released = {"virtual_chassis_id": None, "vc_position": None, "vc_priority": None}
        members = Device.objects.filter(virtual_chassis__in=rows)
        log_bulk_update(list(members), released)
        members.update(**released)
        self.delete_together(rows)


# ─── PLC stations (#570) ─────────────────────────────────────────────────────
class StationViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    """PLC stations: a controller and its modules in slot order.

    Membership is the Device rows' (``station_id`` + ``station_slot`` on a
    device write). The actions here move several members at once - renumber,
    match the rail, rearrange the rail, add a new module - and need change on
    the station and on every device they touch (add, for a new module)."""

    rbac_action_map = {
        "bulk_delete": "delete",
        "reorder": "change", "match_rail": "change", "rearrange_rail": "change",
        "add_module": "change",
    }
    queryset = (
        Station.objects
        .select_related("controller", "site")
        .prefetch_related(TAGS)
        .order_by(NATURAL_NAME)
    )
    serializer_class = StationSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        from .topology_views import _uuid_param

        qs = super().get_queryset().annotate(
            member_n=Count("members", distinct=True))
        if self.action != "list":
            qs = qs.prefetch_related(Prefetch(
                "members",
                queryset=Device.objects.select_related(
                    "device_type", "role", "status", "din_rail", "cabinet", "site",
                ).order_by("station_slot", "name"),
            ))
        if self.request:
            params = self.request.query_params
            search = params.get("search", "").strip()
            if search:
                from .visible_ips import visible_devices

                named = visible_devices(self.request).filter(name__icontains=search)
                qs = qs.filter(
                    Q(name__icontains=search) | Q(description__icontains=search)
                    | Q(controller__in=named) | cf_text_q(qs.model, search)
                )
            for param, field in (("site", "site_id"),
                                 ("controller", "controller_id")):
                value = _uuid_param(params, param)
                if value:
                    qs = qs.filter(**{field: value})
        return qs

    # ── who may move the devices ────────────────────────────────────────
    def _devices_editable(self, devices, action="change"):
        """Refuse unless the caller may ``action`` every one of ``devices``."""
        from auth_api import rbac

        user = self.request.user
        if user.is_superuser:
            return
        tenant = _get_active_tenant(self.request)
        ids = {d.pk for d in devices}
        if not ids:
            return
        allowed = rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant, pk__in=ids), user, tenant, "device", action)
        if allowed.count() != len(ids):
            raise PermissionDenied(f"device.{action} required on every module it moves.")

    def perform_create(self, serializer):
        controller = serializer.validated_data.get("controller")
        if controller is not None:
            self._devices_editable([controller])
        super().perform_create(serializer)

    def perform_update(self, serializer):
        controller = serializer.validated_data.get("controller")
        if controller is not None and controller.pk != serializer.instance.controller_id:
            self._devices_editable([controller])
        elif "controller_slot" in serializer.validated_data and serializer.instance.controller:
            self._devices_editable([serializer.instance.controller])
        super().perform_update(serializer)

    def _fresh(self, station):
        return Response(self.get_serializer(self.get_queryset().get(pk=station.pk)).data)

    @extend_schema(
        summary="The 3D models of a station's modules, as the 3D room draws them",
        request=None,
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "`devices`: the 3D model drawn for each module the caller may view, "
                "by device id - the shape `/api/cabinets/{id}/models/` answers. A "
                "module without an uploaded model is left out."
            ),
        ),
    )
    @action(detail=True, methods=["get"], url_path="models")
    @revision_scope.scoped
    def device_models(self, request, pk=None):
        """The models the station draws by itself in 3D, in a cabinet or not:
        the cabinet's rules, over the station's modules."""
        station = self.get_object()
        return _models_answer(request, Device.objects.filter(station=station))

    @action(detail=True, methods=["post"], url_path="reorder")
    def reorder(self, request, pk=None):
        """``{"order": [device ids]}``: the members left to right. They keep
        the station's slot numbers, gaps included, handed out in this order."""
        from . import stations

        station = self.get_object()
        if not isinstance(request.data, dict):
            raise ValidationError({"order": "List every member of the station once."})
        with transaction.atomic():
            rows = stations.members(Station.objects.select_for_update().get(pk=station.pk))
            self._devices_editable(rows)
            stations.reorder(station, request.data.get("order"))
        return self._fresh(station)

    @action(detail=True, methods=["post"], url_path="match-rail")
    def match_rail(self, request, pk=None):
        """Renumber the slots from the members' order on their rail."""
        from . import stations

        station = self.get_object()
        with transaction.atomic():
            rows = stations.members(Station.objects.select_for_update().get(pk=station.pk))
            self._devices_editable(rows)
            stations.match_rail(station)
        return self._fresh(station)

    @action(detail=True, methods=["post"], url_path="rearrange-rail")
    def rearrange_rail(self, request, pk=None):
        """Move the members along their rail into slot order, side by side
        from where the leftmost sits; checked against the rest of the rail
        as the cabinet's Arrange checks it."""
        from . import din, stations

        station = self.get_object()
        with transaction.atomic():
            rows = stations.members(Station.objects.select_for_update().get(pk=station.pk))
            self._devices_editable(rows)
            cabinet, placements = stations.rail_placements(station)
            try:
                din.arrange(cabinet, placements)
            except ValidationError as exc:
                detail = exc.detail if isinstance(exc.detail, dict) else {}
                first = next((m for row in detail.get("placements") or []
                              if isinstance(row, dict)
                              for msgs in row.values() for m in msgs), None)
                raise ValidationError({"detail": (
                    f"The modules don't fit in slot order: {first}" if first
                    else "The modules don't fit in slot order.")}) from exc
        return self._fresh(station)

    @action(detail=True, methods=["post"], url_path="add-module")
    def add_module(self, request, pk=None):
        """Create a device in the next free slot (or ``slot``): ``{device_type_id,
        name, role_id?, status_id?, slot?}``. It takes the controller's site,
        location and cabinet, and when the members hang on one rail it goes
        on it, right of the last module. Answers ``{device, placed, note}``."""
        from auth_api import rbac

        from . import stations

        station = self.get_object()
        tenant = _get_active_tenant(request)
        if not request.user.is_superuser and not rbac.has_action(
                request.user, tenant, "device", "add"):
            raise PermissionDenied("device.add required.")
        data = request.data if isinstance(request.data, dict) else {}
        controller = station.controller
        if controller is None:
            raise ValidationError({"detail": "Give the station a controller first."})
        with transaction.atomic():
            locked = Station.objects.select_for_update().get(pk=station.pk)
            rows = stations.members(locked)
            name = data.get("name")
            if isinstance(name, str) and Device.objects.filter(
                    tenant=tenant, name=name.strip()).exists():
                raise ValidationError({"name": [f"A device is called {name.strip()} already."]})
            payload = {
                "name": name,
                "device_type_id": data.get("device_type_id"),
                "role_id": data.get("role_id"),
                "station_id": str(station.pk),
                "station_slot": data.get("slot"),
                "site_id": str(controller.site_id) if controller.site_id else None,
                "location_id": str(controller.location_id) if controller.location_id else None,
            }
            if data.get("status_id"):
                payload["status_id"] = data["status_id"]
            payload = {k: v for k, v in payload.items()
                       if v is not None or k in ("site_id",)}
            state = stations.layout(rows)
            note = ""
            rail = None
            if state["rail"] is not None:
                rail = next(d.din_rail for d in rows if d.din_rail_id)
                end = max(d.din_offset_mm + ((d.device_type.width_mm if d.device_type else None)
                                             or 0) for d in rows if d.din_rail_id)
                payload.update({"cabinet_id": str(rail.cabinet_id),
                                "din_rail_id": str(rail.pk), "din_offset_mm": str(end)})
            ser = DeviceSerializer(data=payload, context=self.get_serializer_context())
            ser.is_valid(raise_exception=False)
            if ser.errors and rail is not None and set(ser.errors) & {
                    "din_offset_mm", "din_rail_id"}:
                # No room right of the last module: made in its slot, off
                # the rail, and the answer says so.
                note = next(iter(ser.errors.get("din_offset_mm")
                                 or ser.errors.get("din_rail_id")))
                for k in ("din_rail_id", "din_offset_mm"):
                    payload.pop(k, None)
                ser = DeviceSerializer(data=payload, context=self.get_serializer_context())
                ser.is_valid(raise_exception=False)
            if ser.errors:
                raise ValidationError(ser.errors)
            device = ser.save(tenant=tenant)
            if not request.user.is_superuser and not rbac.restrict_queryset(
                    Device.objects.filter(pk=device.pk), request.user, tenant,
                    "device", "add").exists():
                raise PermissionDenied("You may not add devices at this site.")
        return Response(
            {"device": {"id": str(device.pk), "name": device.name,
                        "slot": device.station_slot},
             "placed": device.din_rail_id is not None, "note": note},
            status=drf_status.HTTP_201_CREATED,
        )

    def bulk_released(self, obj):
        n = obj.members.count()
        return {"module devices": n} if n else {}

    def perform_destroy(self, instance):
        # Deleting a station releases its modules: they carry on as plain
        # devices, slot cleared, each release in that device's change log.
        released = {"station_id": None, "station_slot": None}
        log_bulk_update(list(instance.members.all()), released)
        instance.members.update(**released)
        super().perform_destroy(instance)

    def bulk_destroy(self, rows):
        released = {"station_id": None, "station_slot": None}
        members = Device.objects.filter(station__in=rows)
        log_bulk_update(list(members), released)
        members.update(**released)
        self.delete_together(rows)


# ─── Regions & Locations ─────────────────────────────────────────────────────
class RegionViewSet(TenantScopedViewSet):
    queryset = Region.objects.all().order_by(NATURAL_NAME)
    serializer_class = RegionSerializer
    pagination_class = StandardPagination

    @action(detail=False, methods=["get"], url_path="boundary-lookup")
    def boundary_lookup(self, request):
        """Search OpenStreetMap (Nominatim) for a boundary polygon by name or
        postal code - "Fyn", "Ringkøbing Kommune", "6900 Denmark".

        Policy-compliant by construction: fired only by an operator's click
        (never autocomplete), one request per click, an identifying
        User-Agent, and the chosen result is STORED on the region so it is
        fetched once. Geometry is pre-simplified via polygon_threshold.
        Boundary data © OpenStreetMap contributors, ODbL.
        """
        import json as _json

        from .nominatim import nominatim_search

        q = (request.query_params.get("q") or "").strip()
        if not q:
            raise ValidationError({"q": "Type a place or postal code."})
        try:
            rows = nominatim_search(
                q, polygons=True, language=request.META.get("HTTP_ACCEPT_LANGUAGE", ""))
        except Exception as exc:  # noqa: BLE001 - surfaced, not raised
            reason = public_error(exc, "see the server log", expected=NETWORK_ERRORS)
            return Response(
                {"detail": f"OpenStreetMap lookup failed: {reason}"},
                status=502,
            )
        candidates = []
        for row in rows:
            geom = row.get("geojson") or {}
            if geom.get("type") not in ("Polygon", "MultiPolygon"):
                continue  # points/lines can't shade a region
            if len(_json.dumps(geom)) > 400_000:
                continue  # cap payloads; a finer polygon helps nobody here
            candidates.append({
                "label": row.get("display_name") or q,
                "kind": f"{row.get('category', '')}/{row.get('type', '')}",
                "boundary": geom,
            })
        return Response({"results": candidates})

    @action(detail=False, methods=["post"], url_path="parse-boundary",
            parser_classes=[MultiPartParser, FormParser, ObjectJSONParser])
    def parse_boundary(self, request):
        """Turn a GeoJSON / QGIS export into a storable boundary (#80).

        Send the file as ``file`` (multipart) or its text as ``geojson``. The
        geometry is validated as WGS84 lon/lat and simplified until it fits the
        stored payload budget; the response reports what that cost, so the UI
        can say why the drawn shape is coarser than the file.

        Parses only - the result goes back to the form and is saved with the
        region, exactly like a boundary chosen from the OSM lookup. That is
        what lets a brand-new region carry an imported boundary too.
        """
        from .geojson_import import GeoJSONError, boundary_from_geojson

        self._tenant_or_403()
        upload = request.FILES.get("file")
        raw = upload.read() if upload is not None else request.data.get("geojson")
        if not raw:
            raise ValidationError(
                {"file": "Attach a .geojson file, or send its text as geojson."}
            )
        try:
            geom, report = boundary_from_geojson(raw)
        except GeoJSONError as exc:
            raise ValidationError({"file": str(exc)}) from exc
        return Response({
            "boundary": geom,
            # Provenance, same slot the Nominatim path fills.
            "boundary_label": (getattr(upload, "name", "") or "Imported GeoJSON")[:255],
            "report": report,
        })

    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        """Bulk parent assignment (issue: build the tree without opening N
        edit forms). {ids: [...], fields: {parent_id: <id|null>}} - the one
        field bulk makes sense for here. Cycle-guarded: the new parent may
        not be one of the selected rows nor sit beneath any of them."""
        ids = bulk_ids(request)
        fields = request.data.get("fields") or {}
        unknown = set(fields) - {"parent_id", "color"}
        if unknown or not fields:
            raise ValidationError(
                {"fields": "Only parent_id and color are bulk-editable here."}
            )
        marker = _marker_updates(fields, ("color",))
        # The serializer's field rules (#350), the parent's tenant included.
        clean_bulk_updates(
            self, {**marker, **({"parent_id": fields["parent_id"]} if "parent_id" in fields else {})}
        )
        rows = list(self.get_queryset().filter(id__in=ids))
        if "parent_id" not in fields:
            with transaction.atomic():
                self.get_queryset().filter(pk__in=[r.pk for r in rows]).update(**marker)
                log_bulk_update(rows, marker)
            return Response({"updated": len(rows)})
        parent = None
        if fields["parent_id"] is not None:
            parent = self.get_queryset().filter(pk=fields["parent_id"]).first()
            if parent is None:
                raise ValidationError({"parent_id": "Unknown region."})
            selected = {str(r.id) for r in rows}
            node = parent
            while node is not None:
                if str(node.id) in selected:
                    raise ValidationError(
                        {"parent_id": "That parent is (or sits beneath) one "
                                      "of the selected regions."}
                    )
                node = node.parent
        with transaction.atomic():
            for r in rows:
                r.parent = parent
                for k, v in marker.items():
                    setattr(r, k, v)
                r.save(update_fields=["parent", *marker])
        return Response({"updated": len(rows)})

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return RegionMiniSerializer
        return RegionSerializer

    def get_queryset(self):
        qs = super().get_queryset().select_related("parent")
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            parent = self.request.query_params.get("parent")
            if parent:
                qs = qs.filter(parent_id=parent)
        if self.get_serializer_class() is RegionSerializer:
            # The site and sub-region counts, once per page (#444).
            qs = qs.annotate(
                site_count_annotated=_visible_n(self, "sites"),
                child_count_annotated=_visible_n(self, "children"),
            )
        return qs.order_by(NATURAL_NAME)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.children.count() + obj.sites.count()
        if n:
            return Response(
                {"detail": "This region still has sub-regions or sites - "
                           "reassign them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class LocationViewSet(ImageAttachmentMixin, TenantScopedViewSet):
    queryset = Location.objects.all().order_by(natural("site__name"), NATURAL_NAME)
    serializer_class = LocationSerializer
    pagination_class = StandardPagination

    @action(detail=True, methods=["get"], url_path="plan")
    def plan(self, request, pk=None):
        """The part of a floor plan this location is drawn on (its page's
        Floor plan tab): ``area_plan_region``."""
        return Response(area_plan_region(self, request, "location", self.get_object()))

    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        """Colour and icon for many locations at once (#183):
        ``{ids: [...], fields: {color?, icon?}}``."""
        ids = bulk_ids(request)
        fields = request.data.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValidationError({"fields": "Provide at least one field to update."})
        unknown = sorted(set(fields) - {"color", "icon"})
        if unknown:
            raise ValidationError({"fields": f"Unknown field(s): {', '.join(unknown)}."})
        updates = _marker_updates(fields, ("color", "icon"))
        # The serializer's field rules (#350); its row rules are about the
        # parent and site, which this never sets.
        updates = clean_bulk_updates(self, updates).updates
        qs = self.get_queryset().filter(pk__in=ids)
        with transaction.atomic():
            rows = list(qs)
            self._check_bulk_local(rows, updates, fields.get("add_tag_ids"))
            updated = qs.update(**updates)
            log_bulk_update(rows, updates)
            self._assert_bulk_write_in_site_scope(rows)
        return Response({"updated": updated})

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return LocationPickerSerializer
        return LocationSerializer

    def get_queryset(self):
        qs = super().get_queryset().select_related("site", "parent", "location_type", "status")
        # Detail tabs show Devices/Racks/Cabinets counts; annotated so the
        # serializer serves them without an N+1 per row, and narrowed to the
        # rows the reader may view (#438).
        qs = qs.annotate(
            device_count_annotated=_visible_n(self, "devices"),
            rack_count_annotated=_visible_n(self, "racks"),
            cabinet_count_annotated=_visible_n(self, "cabinets"),
            room_count_annotated=_visible_n(self, "rooms"),
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = (
                    qs.filter(name__icontains=s) | qs.filter(code__icontains=s)
                    | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
                )
            for param, field in (("site", "site_id"), ("parent", "parent_id"),
                                 ("status", "status")):
                val = self.request.query_params.get(param)
                if val:
                    qs = qs.filter(**{field: val})
            # ?location_type=<id>, or ``none`` for the locations without one.
            lt = self.request.query_params.get("location_type", "").strip()
            if lt.lower() == "none":
                qs = qs.filter(location_type__isnull=True)
            elif lt:
                from .topology_views import _uuid_param

                qs = qs.filter(
                    location_type_id=_uuid_param(self.request.query_params, "location_type")
                )
        return qs

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        if obj.children.count():
            return Response(
                {"detail": "This location has sub-locations - delete them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        if obj.rooms.exists():
            return Response(
                {"detail": "This location has rooms - delete or move them first."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class LocationTypeViewSet(BulkEditMixin, TenantScopedViewSet):
    """Location types - the editable catalog of what kind of place a location
    is (Building, Floor, Manhole…). Ships empty. Deleting a type leaves its
    locations in place without a type."""

    queryset = LocationType.objects.all().order_by(NATURAL_NAME)
    serializer_class = LocationTypeSerializer
    pagination_class = StandardPagination
    bulk_edit = BulkEditSpec(fields=("color", "icon", "description"), tags=False)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return LocationTypeMiniSerializer
        return LocationTypeSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(Q(name__icontains=s) | Q(description__icontains=s))
        if self.get_serializer_class() is LocationTypeSerializer:
            qs = qs.annotate(location_count_annotated=_visible_n(self, "locations"))
        return qs

    def _slug(self, serializer, tenant):
        check_name_and_slug(
            serializer, tenant, LocationType,
            message="A location type with this name already exists.", empty="Give the type a name.",
        )

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()


class AreaTypeViewSet(BulkEditMixin, TenantScopedViewSet):
    """Area types - the editable catalog of what a plain floor-plan area is
    (Parking, Fence, Road, Gate…), with its colour, fill pattern and icon.
    Ships empty. Deleting a type leaves its areas in place without a type."""

    queryset = AreaType.objects.all().order_by(NATURAL_NAME)
    serializer_class = AreaTypeSerializer
    pagination_class = StandardPagination
    bulk_edit = BulkEditSpec(fields=("color", "pattern", "icon", "description"), tags=False)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return AreaTypeMiniSerializer
        return AreaTypeSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(Q(name__icontains=s) | Q(description__icontains=s))
        if self.get_serializer_class() is AreaTypeSerializer:
            qs = qs.annotate(area_count_annotated=_visible_n(self, "areas"))
        return qs

    def _slug(self, serializer, tenant):
        check_name_and_slug(
            serializer, tenant, AreaType,
            message="An area type with this name already exists.", empty="Give the type a name.",
        )

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()


class BuildingMaterialViewSet(BulkEditMixin, TenantScopedViewSet):
    """Building materials (#648) - what walls and ceilings are made of, with
    a texture, a colour and a usual thickness. Starts with a few per tenant.
    Deleting one leaves its walls in place with the plan's material."""

    queryset = BuildingMaterial.objects.all().order_by(NATURAL_NAME)
    serializer_class = BuildingMaterialSerializer
    pagination_class = StandardPagination
    bulk_edit = BulkEditSpec(
        fields=("texture", "color", "thickness_mm", "description"), tags=False)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return BuildingMaterialMiniSerializer
        return BuildingMaterialSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(Q(name__icontains=s) | Q(description__icontains=s))
        if self.get_serializer_class() is BuildingMaterialSerializer:
            qs = qs.annotate(wall_count_annotated=_visible_n(self, "walls"))
        return qs

    def _slug(self, serializer, tenant):
        check_name_and_slug(
            serializer, tenant, BuildingMaterial,
            message="A material with this name already exists.",
            empty="Give the material a name.",
        )

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()


class SensitivityLabelViewSet(BulkEditMixin, TenantScopedViewSet):
    """Sensitivity labels - the editable catalog PDF reports are marked with
    (Public, Internal, Confidential…), each with a colour and an optional
    icon. A starter set is seeded once per tenant (api/sensitivity.py).
    Marking one the default takes the flag from the tenant's other labels.
    ``?picker=1`` lists the short form the report dialog reads."""

    queryset = SensitivityLabel.objects.all().order_by("weight", NATURAL_NAME)
    serializer_class = SensitivityLabelSerializer
    pagination_class = StandardPagination
    bulk_edit = BulkEditSpec(fields=("color", "icon", "weight", "description"), tags=False)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return SensitivityLabelMiniSerializer
        return SensitivityLabelSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(Q(name__icontains=s) | Q(description__icontains=s))
        return qs

    def _slug(self, serializer, tenant):
        check_name_and_slug(
            serializer, tenant, SensitivityLabel,
            message="A sensitivity label with this name already exists.", empty="Give the label a name.",
        )

    def _take_default(self, serializer, tenant):
        """One default per tenant: the others give it up, each saved so the
        change log shows it."""
        if not serializer.validated_data.get("is_default"):
            return
        others = SensitivityLabel.objects.filter(tenant=tenant, is_default=True)
        if serializer.instance is not None:
            others = others.exclude(pk=serializer.instance.pk)
        for other in others:
            other.is_default = False
            other.save(update_fields=["is_default", "updated_at"])

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        with transaction.atomic():
            self._take_default(serializer, tenant)
            serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        with transaction.atomic():
            self._take_default(serializer, tenant)
            serializer.save()


class RoomViewSet(BulkEditMixin, ImageAttachmentMixin, TenantScopedViewSet):
    """Rooms inside a location (Region → Site → Location → Room). Filters:
    ``?site=``, ``?location=`` (with ``include_descendants=1`` the rooms of
    its sub-locations too), ``?status=``, ``?tag=<slug>``, ``?search=``;
    ``?picker=1`` answers the mini rows."""

    queryset = Room.objects.all().order_by(
        natural("location__site__name"), natural("location__name"), NATURAL_NAME
    )
    serializer_class = RoomSerializer
    pagination_class = StandardPagination
    bulk_edit = BulkEditSpec(fields=("status_id", "color", "description"), custom_fields=True)

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return RoomMiniSerializer
        return RoomSerializer

    @action(detail=True, methods=["get"], url_path="plan")
    def plan(self, request, pk=None):
        """The part of a floor plan this room is drawn on (its page's Floor
        plan tab): ``area_plan_region``."""
        return Response(area_plan_region(self, request, "room", self.get_object()))

    def get_queryset(self):
        from .topology_views import _uuid_param

        qs = (
            super().get_queryset()
            .select_related("location", "location__site", "status")
            .prefetch_related(TAGS)
            .annotate(
                device_count_annotated=_visible_n(self, "devices"),
                rack_count_annotated=_visible_n(self, "racks"),
                cabinet_count_annotated=_visible_n(self, "cabinets"),
            )
        )
        if not self.request:
            return qs
        params = self.request.query_params
        s = params.get("search", "").strip()
        if s:
            qs = qs.filter(
                Q(name__icontains=s) | Q(code__icontains=s)
                | Q(description__icontains=s) | cf_text_q(qs.model, s)
            )
        site = _uuid_param(params, "site")
        if site:
            qs = qs.filter(location__site_id=site)
        location = _uuid_param(params, "location")
        if location:
            if params.get("include_descendants") in ("1", "true"):
                qs = qs.filter(location_id__in=_location_subtree(location))
            else:
                qs = qs.filter(location_id=location)
        status = _uuid_param(params, "status")
        if status:
            qs = qs.filter(status_id=status)
        # ?tag=<slug> (repeatable) - AND, as on the device list.
        tag_slugs = [t for t in params.getlist("tag") if t]
        for slug in tag_slugs:
            qs = qs.filter(tags__slug=slug)
        if tag_slugs:
            qs = qs.distinct()
        return qs


def _location_subtree(location_id) -> set:
    """``location_id`` and every location nested under it."""
    ids = {location_id}
    frontier = {location_id}
    while frontier:
        frontier = set(
            Location.objects.filter(parent_id__in=frontier)
            .exclude(pk__in=ids).values_list("pk", flat=True)
        ) - ids
        ids |= frontier
    return ids


# ─── Config Contexts ─────────────────────────────────────────────────────────
class ConfigContextViewSet(BulkEditMixin, TenantScopedViewSet):
    queryset = ConfigContext.objects.all().order_by("weight", NATURAL_NAME)
    serializer_class = ConfigContextSerializer
    pagination_class = StandardPagination
    # The data and the criteria belong to one context: not bulk edits.
    bulk_edit = BulkEditSpec(fields=("is_active", "weight", "description"), tags=False)

    def get_queryset(self):
        qs = super().get_queryset().prefetch_related(
            "regions", "sites", "device_roles", "platforms", "tags"
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        return qs.order_by("weight", NATURAL_NAME)


# ─── Export templates ────────────────────────────────────────────────────────
class ConfigBundleViewSet(BulkEditMixin, TenantScopedViewSet):
    """Filter with ``?role=<id>`` (bundles bound to that role) and ``?search=``."""

    queryset = ConfigBundle.objects.all().order_by(NATURAL_NAME)
    serializer_class = ConfigBundleSerializer
    pagination_class = StandardPagination
    bulk_edit = BulkEditSpec(fields=("description",), tags=False)

    def get_queryset(self):
        qs = super().get_queryset().prefetch_related("templates", "roles")
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s)
            role = self.request.query_params.get("role")
            if role:
                qs = qs.filter(roles__id=role)
        return qs.distinct()


class ExportTemplateViewSet(
    TextVersionsMixin, TemplateCheckMixin, BulkEditMixin, TenantScopedViewSet
):
    queryset = ExportTemplate.objects.all().order_by(NATURAL_NAME)
    serializer_class = ExportTemplateSerializer
    pagination_class = StandardPagination
    versions_field = "template_code"
    check_field = "template_code"
    rbac_action_map = {
        **BulkEditMixin.rbac_action_map, "validate_template": "view", "lint": "view",
    }
    # The code, type and file name belong to one template: not bulk edits.
    bulk_edit = BulkEditSpec(fields=("as_attachment", "description"), tags=False)

    def check_environment(self):
        from .export_templates import _env

        return _env()

    @extend_schema(request=dict, responses={200: dict})
    @action(detail=True, methods=["post"])
    def lint(self, request, pk=None):
        """The CLI check on a rendered ``output`` (#465): warnings for
        top-level commands the platform's vocabulary does not know. Reads
        only configs of this tenant the caller may view; never blocks."""
        from .cli_lint import lint_render
        from .text_versions import CHECK_MAX_CHARS, check_rate_limited
        from .views import _get_active_tenant

        tmpl = self.get_object()
        data = request.data if hasattr(request.data, "get") else {}
        output = data.get("output", "")
        if not isinstance(output, str):
            return Response({"output": ["A string."]}, status=drf_status.HTTP_400_BAD_REQUEST)
        if len(output) > CHECK_MAX_CHARS:
            return Response(
                {"output": ["Too long to check."]}, status=drf_status.HTTP_400_BAD_REQUEST
            )
        if check_rate_limited(request.user, "template-lint"):
            return Response(
                {"detail": "Too many checks. Try again in a minute."},
                status=drf_status.HTTP_429_TOO_MANY_REQUESTS,
            )
        return Response(lint_render(tmpl, _get_active_tenant(request), request.user, output))

    def bulk_notes(self, rows):
        """A template in a config bundle leaves it, as its single delete does:
        named first, so the bundles are no surprise."""
        through = ConfigBundle.templates.through
        counts: dict = {}
        for tid in through.objects.filter(
            exporttemplate_id__in=[r.pk for r in rows]
        ).values_list("exporttemplate_id", flat=True):
            counts[tid] = counts.get(tid, 0) + 1
        return [
            {"id": str(r.pk), "name": str(r), "label": "In a config bundle",
             "detail": f"Leaves {n} bundle{'' if n == 1 else 's'}."}
            for r in rows if (n := counts.get(r.pk))
        ]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            ot = self.request.query_params.get("object_type")
            if ot:
                qs = qs.filter(object_type=ot)
        return qs

    def _render(self, request, *, preview=False):
        """The list render, or with ``?object=<id>`` the one object's (C1):
        that row of the template's type, tenant-, row- and site-checked. An
        id of another type or out of reach is a 404, not a different row."""
        from jinja2 import TemplateError

        from .export_templates import object_for, render_export_template, render_object_config
        from .views import _get_active_tenant

        tmpl = self.get_object()
        tenant = _get_active_tenant(request)
        object_id = request.query_params.get("object")
        try:
            if tmpl.is_directory:
                # A directory template writes files per device: a dict of
                # ``{path: row}`` rather than one text.
                from .config_bundles import render_template_files

                if not object_id:
                    raise ValueError(
                        f"{tmpl.name} renders a directory of files per device; "
                        "name the device with ?object=."
                    )
                obj = object_for(tmpl, tenant, request.user, object_id)
                if obj is None:
                    raise NotFound("Unknown object for this template.")
                return render_template_files(tmpl, obj, request.user), tmpl
            if object_id:
                obj = object_for(tmpl, tenant, request.user, object_id)
                if obj is None:
                    raise NotFound("Unknown object for this template.")
                return render_object_config(tmpl, obj, tenant, request.user), tmpl
            return render_export_template(
                tmpl, tenant, request.user, preview=preview
            ), tmpl
        except (ValueError, TemplateError) as exc:
            return None, exc

    @staticmethod
    def _render_error(exc):
        """A failed render as a 400. A render stopped by a render limit
        (time, output size, loop steps) also names ``template_code``."""
        from .export_templates import is_render_limit_error

        body = {"detail": str(exc)}
        if is_render_limit_error(exc):
            body["template_code"] = [str(exc)]
        return Response(body, status=drf_status.HTTP_400_BAD_REQUEST)

    @extend_schema(parameters=[OpenApiParameter(
        "object", OpenApiTypes.UUID, description="Render for this one object of the template's type.",
    )])
    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        """Render and return the text as JSON (for the editor preview pane).
        Over the first rows only; ``count`` in the template stays the total.
        ``?object=<id>`` renders that one object instead."""
        out, info = self._render(request, preview=True)
        if out is None:
            return self._render_error(info)
        if isinstance(out, dict):
            # A directory template: each file on its own, keyed by path.
            return Response({"output": "", "files": out})
        return Response({"output": out})

    @extend_schema(parameters=[OpenApiParameter(
        "object", OpenApiTypes.UUID, description="Render for this one object of the template's type.",
    )])
    @action(detail=True, methods=["get"])
    def render(self, request, pk=None):
        """Render and return as a downloadable file: every row the caller may
        view in one file, or with ``?object=<id>`` that one object."""
        from django.http import HttpResponse

        out, info = self._render(request)
        if out is None:
            return self._render_error(info)
        from .export_templates import safe_mime_type

        tmpl = info
        if isinstance(out, dict):
            # A directory template downloads as a tarball of its files.
            from .config_bundles import tar_of

            try:
                archive = tar_of(out, tmpl.name)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=drf_status.HTTP_400_BAD_REQUEST)
            resp = HttpResponse(archive, content_type="application/x-tar")
            resp["Content-Disposition"] = f'attachment; filename="{tmpl.name}.tar"'
            resp["X-Content-Type-Options"] = "nosniff"
            return resp
        # Always a download of an inert type, never a page on this origin:
        # the body is whatever the template's author wrote (#195). The SPA
        # fetches the text and saves it under the declared type itself.
        resp = HttpResponse(
            out, content_type=f"{safe_mime_type(tmpl.mime_type)}; charset=utf-8"
        )
        ext = (tmpl.file_extension or "txt").lstrip(".")
        resp["Content-Disposition"] = f'attachment; filename="{tmpl.name}.{ext}"'
        resp["X-Content-Type-Options"] = "nosniff"
        return resp


class LabelTemplateViewSet(
    LocalCopyMixin, CatalogLocalityMixin, TextVersionsMixin, TemplateCheckMixin,
    BulkEditMixin, TenantScopedViewSet,
):
    """Printable per-object label templates (Jinja2 HTML + QR, sized in mm).

    CRUD, plus ``fields`` (token reference for the editor), ``preview`` (render an
    unsaved draft against a sample object), and ``render`` (render the saved
    template against a set of objects for the print sheet). All rendering is
    tenant-scoped and sandboxed, and runs as the person who prints: a
    template never reads more than its reader may view.

    Global, or local to a site under enhanced site separation
    (CatalogLocalityMixin, ``copy`` in api.catalog_copies). The default flag
    is per scope: a site's local default and the global one.
    """

    queryset = LabelTemplate.objects.all().order_by(NATURAL_NAME)
    serializer_class = LabelTemplateSerializer
    pagination_class = StandardPagination
    # Size, markup and the default flag belong to one template: not bulk edits.
    bulk_edit = BulkEditSpec(fields=("qr_enabled", "description"), tags=False)
    versions_field = "template_html"
    check_field = "template_html"
    rbac_action_map = {**BulkEditMixin.rbac_action_map, "validate_template": "view",
                       **COPY_ACTIONS}
    copy_fields = ("object_type", "description", "width_mm", "height_mm", "margin_mm",
                   "template_html", "css", "qr_enabled", "qr_content", "qr_size_mm")

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        extra = self._site_default_kwargs(serializer, field_name="owning_site")
        self._check_targets(serializer, tenant, extra)
        serializer.save(tenant=tenant, **extra)

    def perform_update(self, serializer):
        self._check_targets(serializer, self._tenant_or_403(), {})
        serializer.save()

    @staticmethod
    def _check_targets(serializer, tenant, extra) -> None:
        """Under site separation a template's device types and roles are
        usable where it is: global ones, or its own site's."""
        from core.effective_settings import separation_enabled

        from .catalog_copies import usable_at

        if not separation_enabled(tenant):
            return
        data, inst = serializer.validated_data, serializer.instance
        site = extra.get("owning_site", data.get(
            "owning_site", inst.owning_site if inst is not None else None))
        site_pk = getattr(site, "pk", None)
        errors = {}
        for key, field in (("device_types", "device_type_ids"), ("roles", "role_ids")):
            rows = data.get(key)
            if rows is None:
                rows = list(getattr(inst, key).all()) if inst is not None else []
            bad = sorted(str(r) for r in rows if not usable_at(r, site_pk))
            if bad:
                errors[field] = f"Local to another site: {', '.join(bad)}."
        if errors:
            raise ValidationError(errors)

    def check_locality_change(self, obj, site) -> None:
        from core.effective_settings import separation_enabled

        from .catalog_copies import usable_at

        site_pk = getattr(site, "pk", None)
        if separation_enabled(obj.tenant):
            bad = sorted(str(r) for r in [*obj.device_types.all(), *obj.roles.all()]
                         if not usable_at(r, site_pk))
            if bad:
                raise ValidationError(
                    {"site_id": f"Targets local to another site: {', '.join(bad)}."})
        # A default belongs to its scope: moving it would replace the new
        # scope's default without anyone choosing that.
        obj.is_default = False

    def copy_related(self, origin, copy, site) -> None:
        from .catalog_copies import usable_at

        copy.device_types.set([d for d in origin.device_types.all() if usable_at(d, site.pk)])
        copy.roles.set([r for r in origin.roles.all() if usable_at(r, site.pk)])
        if self.request.user.is_authenticated:
            copy.created_by = self.request.user
            copy.save(update_fields=["created_by"])

    def check_environment(self):
        # The environment LabelTemplateSerializer checks a body with.
        from .label_templates import label_env

        return label_env()

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            from django.db.models import Q

            ot = self.request.query_params.get("object_type")
            if ot:
                qs = qs.filter(object_type=ot)
            # Optional targeting filters: return templates that either carry no
            # restriction OR name this device-type/role - so the print menu on a
            # given device shows exactly the labels that apply to it (an empty
            # restriction is universal). AND across the two dimensions mirrors
            # LabelTemplate.applies_to.
            dt = self.request.query_params.get("device_type")
            if dt:
                qs = qs.filter(
                    Q(device_types__isnull=True) | Q(device_types=dt)
                ).distinct()
            role = self.request.query_params.get("role")
            if role:
                qs = qs.filter(Q(roles__isnull=True) | Q(roles=role)).distinct()
        # The targeting ids and names, once per page rather than per row (#444).
        return qs.prefetch_related("device_types", "roles")

    def _view_scoped(self, model, object_type, qs):
        """Narrow ``qs`` to rows the caller may actually VIEW - tenant plus the
        row/site RBAC restriction for the target type. Rendering a label must
        not leak a name/serial/IP/custom field of an object the user couldn't
        retrieve directly (row/site isolation)."""
        from auth_api import rbac

        tenant = _get_active_tenant(self.request)
        if any(f.name == "tenant" for f in model._meta.concrete_fields):
            qs = qs.filter(tenant=tenant)
        return rbac.restrict_queryset(
            qs, self.request.user, tenant, object_type, "view"
        )

    def _objects(self, object_type, ids):
        """View-authorised objects of ``object_type`` for the given ids."""
        from auth_api.object_types import model_for

        model = model_for(object_type)
        if model is None:
            return None
        qs = self._view_scoped(model, object_type, model.objects.filter(pk__in=ids))
        return list(qs)

    def _first_object(self, object_type):
        """One representative, view-authorised object of the type, for the
        editor's zero-setup live preview. Returns a 1-list or []."""
        from auth_api.object_types import model_for

        model = model_for(object_type)
        if model is None:
            return []
        obj = self._view_scoped(model, object_type, model.objects.all()).first()
        return [obj] if obj else []

    def _base_url(self, request) -> str:
        return request.build_absolute_uri("/").rstrip("/")

    @action(detail=False, methods=["get"])
    def fields(self, request):
        """Token reference for the editor: `GET ?object_type=…`."""
        from .label_templates import available_fields

        ot = request.query_params.get("object_type", "")
        data = available_fields(ot, tenant=_get_active_tenant(request))
        if data is None:
            return Response(
                {"detail": "Unknown object type."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        return Response(data)

    @action(detail=False, methods=["post"])
    def preview(self, request):
        """Render an unsaved draft against one sample object (editor preview)."""
        from jinja2 import TemplateError

        from .label_templates import render_label
        from .models import LabelTemplate

        d = request.data
        object_type = d.get("object_type") or ""
        object_id = d.get("object_id")
        objs = self._objects(object_type, [object_id]) if object_id else None
        if objs is None and object_id:
            return Response(
                {"detail": "Unknown object type."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        if not objs:
            # No sample chosen → preview against the first object of this type in
            # the tenant, so the editor shows a live label with zero setup.
            objs = self._first_object(object_type)
        if not objs:
            return Response(
                {"detail": "No objects of this type exist to preview against."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        draft = LabelTemplate(
            object_type=object_type,
            template_html=d.get("template_html") or "",
            css=d.get("css") or "",
            qr_enabled=bool(d.get("qr_enabled", True)),
            qr_content=d.get("qr_content") or "",
        )
        try:
            out = render_label(
                draft, objs[0], base_url=self._base_url(request),
                tenant=_get_active_tenant(request), user=request.user,
            )
        except TemplateError as exc:
            return Response(
                {"detail": f"Template error: {exc}"},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        return Response(out)

    @action(detail=True, methods=["get"])
    def render(self, request, pk=None):
        """Render the saved template against `?ids=` objects for the print sheet."""
        from jinja2 import TemplateError

        from .label_templates import render_label

        tmpl = self.get_object()
        ids = [i for i in (request.query_params.get("ids") or "").split(",") if i]
        objs = self._objects(tmpl.object_type, ids) or []
        base = self._base_url(request)
        tenant = _get_active_tenant(request)
        out = []
        for obj in objs:
            try:
                rendered = render_label(
                    tmpl, obj, base_url=base, tenant=tenant, user=request.user
                )
            except TemplateError as exc:
                rendered = {"html": f"<pre>{escape(str(exc))}</pre>", "qr": ""}
            out.append({"id": str(obj.pk), **rendered})
        return Response({"labels": out})

    @action(detail=True, methods=["get"])
    def text(self, request, pk=None):
        """Plain-text of the label for `?ids=` objects - for copying into an
        external label-printer program. Returns `{labels:[{id,name,text}]}`."""
        from jinja2 import TemplateError

        from .label_templates import render_label_text

        tmpl = self.get_object()
        ids = [i for i in (request.query_params.get("ids") or "").split(",") if i]
        objs = self._objects(tmpl.object_type, ids) or []
        base = self._base_url(request)
        tenant = _get_active_tenant(request)
        out = []
        for obj in objs:
            try:
                text = render_label_text(
                    tmpl, obj, base_url=base, tenant=tenant, user=request.user
                )
            except TemplateError as exc:
                text = f"Template error: {exc}"
            out.append({"id": str(obj.pk), "name": str(obj), "text": text})
        return Response({"labels": out})

    @action(detail=True, methods=["get"])
    def xlsx(self, request, pk=None):
        """Spreadsheet of the label text for `?ids=` objects - one row each, with
        the text also split line-by-line into columns so it drops straight into
        an external label program's import. Reuses the sandboxed text render."""
        import io

        from django.http import HttpResponse
        from jinja2 import TemplateError
        from openpyxl import Workbook

        from .label_templates import render_label_text
        from .spreadsheet import xlsx_text_row

        tmpl = self.get_object()
        ids = [i for i in (request.query_params.get("ids") or "").split(",") if i]
        objs = self._objects(tmpl.object_type, ids) or []
        if not objs:
            return Response(
                {"detail": "No printable objects - none exist or none are viewable."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        base = self._base_url(request)
        tenant = _get_active_tenant(request)
        rows = []
        max_lines = 0
        for obj in objs:
            try:
                text = render_label_text(
                    tmpl, obj, base_url=base, tenant=tenant, user=request.user
                )
            except TemplateError as exc:
                text = f"Template error: {exc}"
            lines = text.split("\n") if text else []
            max_lines = max(max_lines, len(lines))
            rows.append((str(obj), text, lines))

        wb = Workbook()
        ws = wb.active
        ws.title = "Labels"
        ws.append(["Object", "Label text", *[f"Line {i + 1}" for i in range(max_lines)]])
        for name, text, lines in rows:
            padded = lines + [""] * (max_lines - len(lines))
            ws.append([name, text, *padded])
            xlsx_text_row(ws)
        buf = io.BytesIO()
        wb.save(buf)
        resp = HttpResponse(
            buf.getvalue(),
            content_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
        )
        resp["Content-Disposition"] = f'attachment; filename="labels-{tmpl.pk}.xlsx"'
        return resp

    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        """Print-ready PDF of the saved template against `?ids=` objects.

        `?paper=` picks the page box: ``label`` (default) makes each page the
        label's mm size (one per page) for a label printer; ``a4``/``letter``
        tiles the labels at true size onto that office sheet so an ordinary
        printer prints them at real size without an "actual size" toggle. Either
        way the size is baked into the PDF - HTML `window.print()` can't
        guarantee it (the paper size is dialog-controlled).
        """
        from django.http import HttpResponse
        from jinja2 import TemplateError

        from .label_templates import PAPER_SIZES, render_sheet_pdf

        tmpl = self.get_object()
        ids = [i for i in (request.query_params.get("ids") or "").split(",") if i]
        paper = (request.query_params.get("paper") or "label").lower()
        if paper not in ("label", *PAPER_SIZES):
            paper = "label"
        objs = self._objects(tmpl.object_type, ids) or []
        if not objs:
            return Response(
                {"detail": "No printable objects - none exist or none are viewable."},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        try:
            pdf = render_sheet_pdf(
                tmpl, objs, base_url=self._base_url(request), paper=paper,
                tenant=_get_active_tenant(request), user=request.user,
            )
        except TemplateError as exc:
            return Response(
                {"detail": f"Template error: {exc}"},
                status=drf_status.HTTP_400_BAD_REQUEST,
            )
        resp = HttpResponse(pdf, content_type="application/pdf")
        # Inline so the browser's PDF viewer opens it (print at 100% / actual
        # size), not a download.
        resp["Content-Disposition"] = f'inline; filename="labels-{tmpl.pk}.pdf"'
        return resp


@api_view(["GET"])
@drf_permission_classes([permissions.IsAuthenticated])
def resolve_shortlink(request):
    """Resolve a label short-link (``/l/<tenant>/<type>/<numid>``) to its object.

    Scanning a small QR (or typing a short id) opens the object without carrying
    the full UUID. Because ``numid`` is only unique within a tenant, the link
    names the tenant: the resolver switches the session's active tenant to it (so
    the SPA then loads the object in the right context) - but only after the
    object resolves **view-scoped for this user**, so it never switches a caller
    into a tenant/object they can't see. Anything unresolvable is a 404, leaking
    nothing. Returns ``{object_type, id, tenant, switched}``.
    """
    from auth_api import rbac
    from auth_api.object_types import model_for
    from auth_api.permissions import user_tenants

    otype = (request.query_params.get("type") or "").strip()
    numid = (request.query_params.get("numid") or "").strip()
    tslug = (request.query_params.get("tenant") or "").strip()
    model = model_for(otype)
    not_found = Response({"detail": "Not found."}, status=drf_status.HTTP_404_NOT_FOUND)
    if model is None or not numid.isdecimal():
        return not_found
    if not any(f.name == "numid" for f in model._meta.concrete_fields):
        return not_found  # this type has no human number

    # The named tenant (compact links always carry it); fall back to the active
    # tenant for a bare link.
    if tslug:
        tenant = user_tenants(request.user).filter(slug=tslug).first()
        if tenant and request.auth is not None and request.auth.tenant_id != tenant.pk:
            tenant = None  # a token reads its own tenant only
    else:
        tenant = _get_active_tenant(request)
    if tenant is None:
        return not_found

    qs = model.objects.all()
    if any(f.name == "tenant" for f in model._meta.concrete_fields):
        qs = qs.filter(tenant=tenant)
    qs = rbac.restrict_queryset(qs, request.user, tenant, otype, "view")
    obj = qs.filter(numid=int(numid)).first()
    if obj is None:
        return not_found

    # Point the session at the label's tenant so the SPA opens the object in the
    # right context (only reached once the user has proven view access above).
    switched = request.session.get("current_tenant_id") != str(tenant.id)
    if tenant != _get_active_tenant(request):
        working_site.clear(request)  # a site belongs to one tenant
    request.session["current_tenant_id"] = str(tenant.id)
    return Response(
        {
            "object_type": obj._meta.label_lower,
            "id": str(obj.pk),
            "tenant": {"id": str(tenant.id), "name": tenant.name, "slug": tenant.slug},
            "switched": switched,
        }
    )


# ─── Documents ───────────────────────────────────────────────────────────────
class DocumentCategoryViewSet(TenantScopedViewSet):
    """The editable per-tenant document-category catalog (ships empty)."""

    queryset = DocumentCategory.objects.all().order_by(NATURAL_NAME)
    serializer_class = DocumentCategorySerializer
    pagination_class = StandardPagination


def _in_tenant(label, object_id, tenant) -> bool:
    """True when the ``(label, id)`` target belongs to ``tenant``: its own
    tenant, a shared (tenant-less) catalog row, or its site's tenant. The view
    gate already implies this for everyone but a superuser, whose grant spans
    tenants - a document is stored in the active tenant, so its target must be
    there too."""
    from django.apps import apps as django_apps

    from auth_api.site_paths import site_path_for, site_tenant_q

    try:
        model = django_apps.get_model(label)
    except (LookupError, ValueError):
        return False
    if model._meta.label_lower == "core.tenant":
        return str(object_id) == str(tenant.pk)
    qs = model._default_manager.filter(pk=object_id)
    field = next((f for f in model._meta.fields if f.name == "tenant"), None)
    if field is not None:
        q = Q(tenant=tenant)
        if field.null:
            q |= Q(tenant__isnull=True)
        return qs.filter(q).exists()
    sp = site_path_for(model._meta.model_name, tenant)
    if sp and sp != "id":
        return qs.filter(site_tenant_q(sp, tenant)).exists()
    return False


class DocumentViewSet(TenantScopedViewSet):
    """Files / external links attached to any object.

    List is scoped to one object via ``?object_type=&object_id=`` (the detail-
    page Documents tab) - and only when the caller can *view* that exact target,
    so a foreign object UUID can't enumerate its documents (IDOR). Every
    action holds only documents whose object the caller may view, row- and
    site-scoped with separation on or off (``audit.api.scope_generic_links``);
    update and delete re-check the object. Files are served privately by
    ``download``; a raw ``/media`` URL is never exposed.
    """

    queryset = Document.objects.all()
    serializer_class = DocumentSerializer
    pagination_class = StandardPagination
    # JSON for link/metadata writes; multipart for file uploads.
    parser_classes = [ObjectJSONParser, MultiPartParser, FormParser]

    def get_queryset(self):
        from audit.api import scope_generic_links

        # Every action - list, detail, update, delete, download - holds only
        # documents on objects the caller may view, row- and site-scoped
        # whatever the separation setting (the journal-note rule).
        qs = scope_generic_links(
            self.request, super().get_queryset().select_related("category", "supersedes")
        )
        p = getattr(self.request, "query_params", None)
        if p is None:
            return qs
        from auth_api.object_types import label_for

        otype, oid = p.get("object_type"), p.get("object_id")
        if otype and oid:
            # Detail-page Documents tab: object_type/object_id are attacker-set,
            # so list only when the caller can view that exact target object.
            from audit.api import _can_view_object

            label = label_for(otype)
            if not label or not _can_view_object(self.request, label, oid):
                return qs.none()
            return qs.filter(object_type=label, object_id=oid)
        if otype:
            qs = qs.filter(object_type=label_for(otype) or otype)
        return qs

    def perform_create(self, serializer):
        # A document may only be attached to an object the caller can view
        # (row/site-scoped) - otherwise object_type+object_id are attacker-set.
        from audit.api import _can_view_object, _object_site_id

        otype = serializer.validated_data.get("object_type")
        oid = serializer.validated_data.get("object_id")
        tenant = self._tenant_or_403()
        if not _can_view_object(self.request, otype, str(oid)) or not _in_tenant(
            otype, oid, tenant
        ):
            raise PermissionDenied(
                "You can't attach a document to an object you can't view."
            )
        self._check_supersedes(serializer)
        serializer.save(
            tenant=tenant,
            object_site_id=_object_site_id(otype, str(oid)),
        )

    def _check_target(self, instance):
        """Re-check the document's object on a write: the caller must still
        be able to view it."""
        from audit.api import _can_view_object

        if not _can_view_object(self.request, instance.object_type, str(instance.object_id)):
            raise NotFound("Not found.")

    def _check_supersedes(self, serializer):
        """A newer version may only replace a document the caller can see."""
        from audit.api import _can_view_object

        old = serializer.validated_data.get("supersedes")
        if old is not None and not _can_view_object(
            self.request, old.object_type, str(old.object_id)
        ):
            raise ValidationError({"supersedes": "Not found."})

    def perform_update(self, serializer):
        # A document is bound to its target - retargeting object_type/object_id
        # would move it onto an object the caller can't view, bypassing the
        # create-time gate. Reject any such change (JournalEntry rule).
        self._check_target(serializer.instance)
        inst = serializer.instance
        new_type = serializer.validated_data.get("object_type", inst.object_type)
        new_id = serializer.validated_data.get("object_id", inst.object_id)
        if str(new_type) != str(inst.object_type) or str(new_id) != str(inst.object_id):
            raise PermissionDenied("A document can't be moved to another object.")
        self._check_supersedes(serializer)
        serializer.save()

    def perform_destroy(self, instance):
        self._check_target(instance)
        # Remove the stored file, then the row (mirrors ImageAttachment). A
        # local copy of a type carries its origin's documents by the same file.
        from .type_copies import document_file_shared

        if instance.file and not document_file_shared(instance.file.name,
                                                      exclude_pk=instance.pk):
            instance.file.delete(save=False)
        instance.delete()

    @action(detail=True, methods=["get"], url_path="download")
    def download(self, request, pk=None):
        """Stream a file document as an attachment. Re-checks view scope (the
        object row is already tenant + object_site_id scoped by get_queryset);
        url-only rows have no file → 404."""
        from django.http import FileResponse, Http404

        from audit.api import _can_view_object

        doc = self.get_object()  # 404s if outside the caller's scoped queryset
        # Re-check the target object's view scope (same gate as create) so a
        # file can't be pulled for an object the caller can no longer view.
        if not _can_view_object(request, doc.object_type, str(doc.object_id)):
            raise Http404("Not found.")
        if not doc.file:
            raise Http404("This document is a link, not a file.")
        try:
            fh = doc.file.open("rb")
        except (FileNotFoundError, ValueError) as exc:
            raise Http404("The stored file is missing.") from exc
        import os

        from .document_files import download_type

        name = os.path.basename(doc.file.name)
        # Always a download, never a page on this origin: an attachment,
        # nosniff, a sandbox policy, and octet-stream for any type the browser
        # has no business opening.
        resp = FileResponse(
            fh, as_attachment=True, filename=name, content_type=download_type(name)
        )
        resp["X-Content-Type-Options"] = "nosniff"
        resp["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return resp


# ─── Floor plans ─────────────────────────────────────────────────────────────
class FloorTileTypeViewSet(TenantScopedViewSet):
    """The user-created floor-tile palette. Ships empty - zero built-ins."""

    queryset = FloorTileType.objects.all().order_by(NATURAL_NAME)
    serializer_class = FloorTileTypeSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return FloorTileTypeMiniSerializer
        return FloorTileTypeSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
        if self.get_serializer_class() is FloorTileTypeSerializer:
            qs = qs.annotate(tile_count_annotated=_visible_n(self, "tiles"))
        return qs

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, FloorTileType)

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        self._slug(serializer, tenant)
        serializer.save(tenant=tenant)

    def perform_update(self, serializer):
        self._slug(serializer, self._tenant_or_403())
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.tiles.count()
        if n:
            return Response(
                {"detail": f"{n} placed tile{'s' if n != 1 else ''} use this type."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


def _resolve_route_endpoints(plan, body):
    """Resolve a route request's two endpoints to tile-centre coordinates.

    Each endpoint is ``{"kind": "device"|"rack"|"cabinet", "id": …}``; a
    device resolves to its own tile, else its rack's or cabinet's tile - the
    same fallback ``cable_paths`` uses. Returns ``((a, b, start_a, start_b),
    None)`` on success - ``start`` is ``(height, pole)`` in mm, where the cable
    leaves (a rack's top, a mounted device) and the pole it runs along -
    or ``(None, error_message)``."""
    from .models import Device
    from .mounting import anchor_height_mm, pole_mm
    from .pathfinding import RACK_PLINTH_MM, U_PITCH_MM

    tiles = list(plan.tiles.select_related("rack", "mount_tray"))

    def start(rack=None, tile=None):
        if rack is not None:
            return rack.u_height * U_PITCH_MM + RACK_PLINTH_MM, 0.0
        if tile is not None and tile.mount != "floor":
            return anchor_height_mm(tile, plan), pole_mm(tile)
        return 0.0, 0.0

    def centre(t):
        return (t.x + t.width / 2, t.y + t.height / 2)

    def resolve(spec):
        if not isinstance(spec, dict) or spec.get("kind") not in ("device", "rack", "cabinet"):
            return None, None, "Each endpoint needs kind device|rack|cabinet and id."
        oid = str(spec.get("id") or "")
        if spec["kind"] == "rack":
            t = next((t for t in tiles if str(t.rack_id) == oid), None)
            return (centre(t), start(t.rack), None) if t else (
                None, None, "That rack isn't placed on this plan.")
        if spec["kind"] == "cabinet":
            t = next((t for t in tiles if str(t.cabinet_id) == oid), None)
            return (centre(t), start(), None) if t else (
                None, None, "That cabinet isn't placed on this plan.")
        t = next((t for t in tiles if str(t.device_id) == oid), None)
        if t:
            return centre(t), start(tile=t), None
        try:
            dev = Device.objects.filter(
                id=oid, tenant=plan.tenant
            ).only("rack_id", "cabinet_id").first()
        except DjangoValidationError:
            dev = None
        if dev is None:
            return None, None, "Unknown device."
        # Its rack's tile, else its cabinet's - never a tile that merely has
        # no rack either.
        if dev.rack_id:
            t = next((t for t in tiles if t.rack_id == dev.rack_id), None)
            if t:
                return centre(t), start(t.rack), None
        if dev.cabinet_id:
            t = next((t for t in tiles if t.cabinet_id == dev.cabinet_id), None)
            if t:
                return centre(t), start(), None
        return None, None, "That device (or its rack or cabinet) isn't placed on this plan."

    a, start_a, err_a = resolve(body.get("from"))
    if err_a:
        return None, err_a
    b, start_b, err_b = resolve(body.get("to"))
    if err_b:
        return None, err_b
    return (a, b, start_a, start_b), None


def _clone_drawing(src, dst) -> None:
    """Copy ``src``'s CAD drawing onto plan ``dst``: the file, the render and
    everything read from it, under ``dst``'s own folder. A drawing still
    queued is queued again for the copy; cached layer renders are not
    copied."""
    import os

    from django.core.files.base import ContentFile

    from . import cad_render
    from .models import FloorPlanDrawing

    d = FloorPlanDrawing.objects.filter(floor_plan=src, tenant=src.tenant).first()
    if d is None:
        return
    copy = FloorPlanDrawing(tenant=dst.tenant, floor_plan=dst)
    for f in FloorPlanDrawing._meta.concrete_fields:
        if f.name in ("id", "tenant", "floor_plan", "source", "rendered", "variants",
                      "created_at", "updated_at"):
            continue
        setattr(copy, f.attname, getattr(d, f.attname))
    copy.variants = {}
    with d.source.open("rb") as fh:
        copy.source.save(os.path.basename(d.source.name), ContentFile(fh.read()), save=False)
    if d.rendered:
        with d.rendered.open("rb") as fh:
            copy.rendered.save("drawing.svg", ContentFile(fh.read()), save=False)
    copy.save()
    if copy.status == "queued":
        cad_render.enqueue(copy.pk, copy.source.name)


def _on_plan(item: dict) -> dict:
    """A bulk row without a plan of its own: it stays on (or joins) the plan
    the bulk call is for."""
    return {k: v for k, v in item.items() if k != "floor_plan_id"}


#: What a tile's row reads besides itself: its types, its link, the linked
#: object's room and role, and a device's type (its photo).
TILE_RELATED = (
    "floor_plan__stack", "tile_type", "role_type", "rack__room", "rack__role",
    "cabinet__room", "cabinet__role", "device__room", "device__role",
    "device__device_type", "power_panel", "power_feed", "cooling_source",
    "linked_floor_plan", "rack__rack_type", "cabinet__cabinet_type",
    "device__status", "rack__status", "cabinet__status", "mount_tray",
)
#: The linked object's tags (the plan's filter reads them), and what a rack's
#: reach past its width is read from.
TILE_PREFETCH = ("device__tags", "rack__tags", "cabinet__tags", *reach_lookups("rack__"))


def _plan_tiles(plan):
    return (
        plan.tiles.select_related(*TILE_RELATED)
        .prefetch_related(*TILE_PREFETCH)
        .order_by("y", "x", "id")
    )


def _plan_areas(plan):
    return plan.areas.select_related(
        "room", "location__location_type", "area_type", "opens__stack"
    ).order_by("z", "created_at", "id")


def _plan_labels(plan):
    return plan.labels.select_related("opens__stack").order_by("z", "created_at", "id")


def plan_contents(request, tenant, src, crop=None, view=None) -> dict:
    """What ``contents/`` answers for ``src``: every row of each kind the
    reader may view, as its list endpoint shapes it, and ``version``. With
    ``crop`` (a live view, or a room's part of its floor): the rows inside
    it, in its cells, each with ``crosses_edge``. ``view`` is the live view
    being drawn: its own back labels show, and the shapes on the source that
    open this very view do not (they would only link to themselves)."""
    from auth_api import rbac

    from . import floor_plan_snapshots as snaps

    def visible(qs, slug):
        return rbac.restrict_queryset(qs, request.user, tenant, slug, "view")

    rows = {
        "tiles": (visible(
            _plan_tiles(src),
            "floorplantile",
        ), FloorPlanTileSerializer),
        "trays": (visible(
            src.trays.select_related("lane_set", "tray_type").prefetch_related("cables")
            .order_by(NATURAL_NAME, "id"),
            "floorplantray",
        ), FloorPlanTraySerializer),
        "walls": (visible(src.walls.select_related("material").order_by("label", "id"),
                          "floorplanwall"),
                  FloorPlanWallSerializer),
        "raised_floors": (visible(
            src.raised_floor_areas.order_by("y", "x", "id"),
            "floorplanraisedfloorarea",
        ), FloorPlanRaisedFloorAreaSerializer),
        "areas": (visible(
            _plan_areas(src).exclude(opens_id=view.pk) if view is not None
            else _plan_areas(src),
            "floorplanarea",
        ), FloorPlanAreaSerializer),
        "labels": (visible(
            _plan_labels(src).filter(Q(shown_in__isnull=True) | Q(shown_in_id=view.pk))
            .exclude(opens_id=view.pk) if view is not None
            else _plan_labels(src).exclude(
                shown_in__kind="view", shown_in__source_id=src.pk
            ),
            "floorplanlabel",
        ), FloorPlanLabelSerializer),
    }
    ctx = {"request": request}
    out = {}
    stamps = []
    for key, (qs, ser_cls) in rows.items():
        objs = list(qs)
        if crop is None:
            out[key] = ser_cls(objs, many=True, context=ctx).data
        else:
            # A live view: the source's rows inside the crop, in the
            # view's cells; the ones crossing its edge are locked.
            pairs = snaps.in_crop(key, objs, crop)
            objs = [o for o, _edge in pairs]
            out[key] = snaps.view_data(
                key, pairs, ser_cls(objs, many=True, context=ctx).data, crop
            )
        stamps += [o.updated_at for o in objs]
    # Stored cable routes: those the reader may view, of cables they may
    # view; on a view, those ending on a tile it shows, in its cells.
    # ``stale`` is the stored flag - cable-paths/ also derives moves.
    from .cable_routing import path_data
    from .cable_scope import viewable_cable_ids

    paths = list(visible(src.cable_paths.order_by("created_at", "id"), "floorplancablepath"))
    seen = viewable_cable_ids(request.user, tenant, {p.cable_id for p in paths})
    paths = [p for p in paths if p.cable_id in seen]
    dx = dy = 0
    if crop is not None:
        shown = {str(t["id"]) for t in out["tiles"]}
        paths = [p for p in paths if set(p.tile_ids or []) & shown]
        dx, dy = -crop.x, -crop.y
    out["cable_paths"] = [
        {"cable": str(p.cable_id), **path_data(p, dx=dx, dy=dy)} for p in paths
    ]
    stamps += [p.updated_at for p in paths]
    return {
        "version": max(stamps).isoformat() if stamps else None,
        **out,
    }


def area_plan_region(viewset, request, field: str, obj) -> dict:
    """``GET /api/rooms/<id>/plan/`` and ``/api/locations/<id>/plan/``: the
    part of a floor plan a room or location is drawn on, live and read-only,
    for its page's Floor plan tab.

    ``areas`` lists the areas linked to ``obj`` (``field`` ``room`` or
    ``location``) on the floors the reader may view, which they may view
    themselves: ``{id, name, color, floor_plan: {id, name, stack}}``.
    ``?area=<id>`` (default the first) picks one; ``?margin=`` (cells, 0-50)
    widens it. Then ``area``, ``floor_plan`` (as ``/api/floor-plans/<id>/``
    reads it), ``crop`` (the area's bounding box in whole cells of that
    floor), ``margin``, ``outline`` (the area's outline in the crop's cells)
    and ``contents`` (as ``contents/`` reads it for that crop: the rows
    inside, in the crop's cells, a tile linking what the reader may not view
    reading Hidden). No area: only ``areas``, empty, the rest null."""
    from auth_api import rbac

    from . import floor_plan_snapshots as snaps
    from .topology_views import _uuid_param

    tenant = viewset._tenant_or_403()
    plans = rbac.restrict_queryset(
        FloorPlan.objects.filter(tenant=tenant).exclude(kind="view"),
        request.user, tenant, "floorplan", "view",
    )
    areas = list(rbac.restrict_queryset(
        FloorPlanArea.objects.filter(**{field: obj}, floor_plan__in=plans)
        .select_related("room", "location__location_type", "floor_plan__stack"),
        request.user, tenant, "floorplanarea", "view",
    ).order_by("floor_plan__stack__name", "floor_plan__floor_order", "floor_plan__name",
               "z", "created_at", "id"))

    def row(a):
        fp = a.floor_plan
        linked = a.room.color if a.room_id else (
            a.location.display_color if a.location_id else ""
        )
        return {
            "id": str(a.pk), "name": str(a), "color": linked or a.color or "",
            "floor_plan": {
                "id": str(fp.pk), "name": fp.name,
                "stack": {"id": str(fp.stack_id), "name": fp.stack.name}
                if fp.stack_id else None,
            },
        }

    out = {
        "areas": [row(a) for a in areas], "area": None, "floor_plan": None,
        "crop": None, "margin": 0, "outline": None, "contents": None,
    }
    if not areas:
        return out
    want = _uuid_param(request.query_params, "area")
    area = next((a for a in areas if str(a.pk) == want), None) if want else areas[0]
    if area is None:
        raise NotFound("No such area of this plan.")
    try:
        margin = snaps.parse_margin(request.query_params.get("margin"))
    except ValueError as exc:
        raise ValidationError({"margin": [str(exc)]}) from exc
    floor = FloorPlanViewSet.queryset.get(pk=area.floor_plan_id)
    crop = snaps.area_crop(area, margin, floor.grid_width, floor.grid_height)
    out.update({
        "area": str(area.pk),
        "floor_plan": FloorPlanSerializer(
            floor, context=viewset.get_serializer_context()
        ).data,
        "crop": crop.as_dict(),
        "margin": margin,
        "outline": [[snaps._r(x - crop.x), snaps._r(y - crop.y)]
                    for x, y in snaps.area_outline(area)],
        "contents": plan_contents(request, tenant, floor, crop),
    })
    return out


def _snap_tile(t, plan):
    """(x, y, width, height, orientation) of ``t`` on the grid: a quarter
    turn, whole cells at least one wide, inside the plan. A rack or cabinet
    drawn at its real size keeps that size and its place, because a grid plan
    holds it as it stands (api/real_size.py)."""
    from .real_size import cells, footprint_mm, stands_anywhere

    o = (round(t.orientation / 90) * 90) % 360
    if stands_anywhere(t):
        size = footprint_mm(t.link_kind, t.linked_object)
        if size:
            w, h = (cells(v, plan.cell_mm) for v in size)
            if o % 180:
                w, h = h, w
            if abs(w - t.width) < 0.002 and abs(h - t.height) < 0.002:
                x = min(max(0.0, t.x), max(0.0, plan.grid_width - t.width))
                y = min(max(0.0, t.y), max(0.0, plan.grid_height - t.height))
                return (x, y, t.width, t.height, o)
    w = min(plan.grid_width, max(1, round(t.width)))
    h = min(plan.grid_height, max(1, round(t.height)))
    x = min(max(0, round(t.x)), plan.grid_width - w)
    y = min(max(0, round(t.y)), plan.grid_height - h)
    return (float(x), float(y), float(w), float(h), o)


class FloorPlanViewSet(TenantScopedViewSet):
    """Floor plans' floors. ``?stack=<id>`` lists one floor plan's floors in
    floor order; ``?location=``, ``?site=`` (site-wide floors and those of
    its locations), ``?source=`` (the snapshots of a plan), ``?search=``
    filter."""

    queryset = (
        FloorPlan.objects.select_related(
            "site", "location", "location__site", "drawing", "stack", "source", "base_map",
            "source__stack", "source_area__room", "source_area__location",
            "wall_material", "ceiling_material",
        )
        .prefetch_related(TAGS)
        .order_by(NATURAL_NAME)
    )
    serializer_class = FloorPlanSerializer
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            return FloorPlanMiniSerializer
        return FloorPlanSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            loc = self.request.query_params.get("location")
            if loc:
                qs = qs.filter(location_id=loc)
            from .topology_views import _uuid_param

            site = _uuid_param(self.request.query_params, "site")
            if site:
                qs = qs.filter(site_id=site)

            stack = _uuid_param(self.request.query_params, "stack")
            if stack:
                qs = qs.filter(stack_id=stack).order_by("floor_order", NATURAL_NAME, "pk")
            # The snapshots (copies and live views) taken of one plan.
            source = _uuid_param(self.request.query_params, "source")
            if source:
                qs = qs.filter(source_id=source)
        if self.get_serializer_class() is FloorPlanSerializer:
            from django.db.models import Count, IntegerField, OuterRef, Subquery

            floors = (
                FloorPlan.objects.filter(base_map_id=OuterRef("base_map_id"))
                .order_by().values("base_map_id").annotate(n=Count("pk")).values("n")
            )
            qs = qs.annotate(
                tile_count_annotated=_visible_n(self, "tiles"),
                base_map_floors=Subquery(floors, output_field=IntegerField()),
            )
        return qs

    def perform_create(self, serializer):
        serializer.save(tenant=self._tenant_or_403())

    def perform_destroy(self, instance):
        """Delete the floor; a floor plan left without floors goes too.
        Refused (409) while live views still show it."""
        from .floor_plan_snapshots import refuse_while_viewed
        from .floor_stacks import drop_if_empty

        refuse_while_viewed([instance])
        stack = instance.stack
        with transaction.atomic():
            instance.delete()
            drop_if_empty(stack)

    # ── Snapshots: live views read and write their source (api/floor_plan_snapshots.py)

    def _resolved(self, plan, action="view"):
        """``(source, crop)`` of a live view - whose source the reader must
        be allowed to ``action`` too - or ``(plan, None)`` for a plan."""
        from auth_api import rbac

        from . import floor_plan_snapshots as snaps

        src, crop = snaps.resolve(plan)
        if crop is None:
            return plan, None
        tenant = self._tenant_or_403()
        if src.tenant_id != plan.tenant_id or not rbac.restrict_queryset(
            FloorPlan.objects.filter(pk=src.pk), self.request.user, tenant,
            "floorplan", action,
        ).exists():
            raise PermissionDenied(
                f"You may not {action} {src.name}, the plan this view shows."
            )
        return src, crop

    @staticmethod
    def _not_on_view(plan, what="This"):
        """A view takes its grid, background and drawing from its source:
        refuse writing them on the view."""
        from . import floor_plan_snapshots as snaps

        if snaps.is_view(plan):
            src = plan.source.name if plan.source_id else "its source"
            raise ValidationError(
                {"detail": f"{what} belongs to {src}, the plan this view shows. "
                           "Change it there."}
            )

    @staticmethod
    def _orphan(plan):
        from . import floor_plan_snapshots as snaps

        if snaps.is_view(plan) and plan.source_id is None:
            raise ValidationError(
                {"detail": "The plan this view showed is gone. Unlink or delete the view."}
            )

    def _stack_for(self, request, stack_id, action):
        """The tenant's floor plan ``stack_id`` if the user may ``action`` it
        (floor plans follow the ``floorplan`` permission), else a 400 that
        reads like an unknown id."""
        from auth_api import rbac

        from .topology_views import _uuid_param

        tenant = self._tenant_or_403()
        sid = _uuid_param({"stack_id": stack_id}, "stack_id") if stack_id else None
        qs = FloorPlanStack.objects.filter(tenant=tenant, pk=sid) if sid else \
            FloorPlanStack.objects.none()
        stack = rbac.restrict_queryset(
            qs.select_related("site", "location", "location__site"),
            request.user, tenant, "floorplan", action,
        ).first()
        if stack is None:
            raise ValidationError({"stack_id": ["Unknown floor plan."]})
        return stack

    @action(detail=True, methods=["post"], url_path="move")
    def move(self, request, pk=None):
        """Move this floor to another floor plan at the same site, on top of
        its floors: ``{"stack_id": "<id>"}``. The floor plan it leaves goes
        when it has no floors left."""
        from .floor_stacks import move_floor

        plan = self.get_object()
        target = self._stack_for(request, request.data.get("stack_id"), "change")
        with transaction.atomic():
            move_floor(plan, target)
            self._assert_bulk_write_in_site_scope([plan.pk])
        plan.refresh_from_db()
        return Response(self.get_serializer(plan).data)

    @action(detail=True, methods=["post"], url_path="split")
    def split(self, request, pk=None):
        """Make this floor a floor plan of its own: ``{"name": "…"}``
        (optional; default the floor's name). Answers the new floor plan."""
        from auth_api import rbac

        from .floor_stacks import split_floor

        tenant = self._tenant_or_403()
        if not rbac.has_action(request.user, tenant, "floorplan", "add"):
            raise PermissionDenied("Not allowed.")
        plan = self.get_object()
        name = request.data.get("name")
        with transaction.atomic():
            stack = split_floor(plan, name if isinstance(name, str) else None)
            self._assert_bulk_write_in_site_scope([plan.pk])
        return Response(
            FloorPlanStackSerializer(stack, context=self.get_serializer_context()).data,
            status=drf_status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="snapshot")
    def snapshot(self, request, pk=None):
        """A rectangle of this plan as a plan of its own:
        ``{"name", "crop": {"x", "y", "w", "h"}, "mode": "copy" | "view",
        "target": "plan" | "floor"}`` - or, in place of ``crop``,
        ``"area_id"`` (a room, location or area drawn on the plan) and
        ``"margin"`` (cells, 0-50): the area's bounding box in whole cells; a
        view taken so follows the area as it moves or changes size.
        ``copy`` copies what the crop holds
        (clipped at its edge where the geometry allows, the rest copied whole
        and listed under ``crossing``), with the background cut to it;
        ``view`` makes a live view of the crop (site-wide plans snapshot to
        site-wide plans). ``target`` ``plan`` makes a
        floor plan of its own at this plan's location, ``floor`` a new floor
        of this floor plan. Needs view on this plan and ``floorplan · add``.
        A snapshot of a view is a snapshot of the plan it shows."""
        from audit.context import cause
        from auth_api import rbac

        from . import floor_plan_snapshots as snaps
        from .floor_stacks import clash_message, name_clash, name_taken

        tenant = self._tenant_or_403()
        if not rbac.has_action(request.user, tenant, "floorplan", "add"):
            raise PermissionDenied("Not allowed.")
        plan = self.get_object()
        self._orphan(plan)
        body = request.data if hasattr(request.data, "get") else {}
        mode = body.get("mode")
        if mode not in ("copy", "view"):
            raise ValidationError({"mode": ["copy or view."]})
        target = body.get("target") or "plan"
        if target not in ("plan", "floor"):
            raise ValidationError({"target": ["plan or floor."]})
        maxlen = FloorPlan._meta.get_field("name").max_length or 128
        name = body.get("name")
        name = name.strip() if isinstance(name, str) else ""
        if not name:
            raise ValidationError({"name": ["Name the snapshot."]})
        if len(name) > maxlen:
            raise ValidationError({"name": [f"At most {maxlen} characters."]})
        src, outer = self._resolved(plan)
        frame = outer if outer is not None else snaps.Crop(
            0, 0, plan.grid_width, plan.grid_height
        )
        area, margin = None, 0
        if body.get("area_id") not in (None, ""):
            area, margin, crop = self._snapshot_area(request, src, frame, body)
        else:
            try:
                crop = snaps.parse_crop(body.get("crop"), frame.w, frame.h)
            except ValueError as exc:
                raise ValidationError({"crop": [str(exc)]}) from exc
            crop = snaps.Crop(crop.x + frame.x, crop.y + frame.y, crop.w, crop.h)
        stack = None
        if target == "floor":
            stack = plan.stack
            if stack is None:
                raise ValidationError({"target": ["This plan is not a floor of a floor plan."]})
            if not rbac.restrict_queryset(
                FloorPlanStack.objects.filter(pk=stack.pk), request.user, tenant,
                "floorplan", "add",
            ).exists():
                raise PermissionDenied("You may not add floors to this floor plan.")
            if name_taken(stack, name):
                raise ValidationError({"name": ["This floor plan already has a floor with that name."]})
        elif name_clash(tenant.pk, src.site_id, src.location_id, name):
            raise ValidationError({"name": [clash_message(src.location_id)]})
        with transaction.atomic(), cause(f"Snapshot of {src.name}"[:255]):
            dst, crossing = snaps.make_snapshot(
                src, crop, name=name, mode=mode, stack=stack, area=area, margin=margin
            )
            self._assert_bulk_write_in_site_scope([dst.pk], "add")
        data = FloorPlanSerializer(dst, context=self.get_serializer_context()).data
        return Response({**data, "crossing": crossing}, status=drf_status.HTTP_201_CREATED)

    def _snapshot_area(self, request, src, frame, body):
        """``(area, margin, crop)`` for a snapshot taken of a room, location
        or area drawn on ``src``: the area's bounding box in whole cells,
        ``margin`` more on each side, inside ``frame`` (the view's rectangle
        when the snapshot is taken through a view). The area must be one of
        ``src``'s the reader may view."""
        from auth_api import rbac

        from . import floor_plan_snapshots as snaps
        from .topology_views import _uuid_param

        tenant = self._tenant_or_403()
        aid = _uuid_param({"area_id": body.get("area_id")}, "area_id")
        area = rbac.restrict_queryset(
            FloorPlanArea.objects.filter(floor_plan=src, floor_plan__tenant=tenant, pk=aid)
            .select_related("room", "location"),
            request.user, tenant, "floorplanarea", "view",
        ).first() if aid else None
        if area is None:
            raise ValidationError({"area_id": ["Unknown area on this plan."]})
        try:
            margin = snaps.parse_margin(body.get("margin"))
        except ValueError as exc:
            raise ValidationError({"margin": [str(exc)]}) from exc
        c = snaps.area_crop(area, margin, src.grid_width, src.grid_height)
        x, y = max(c.x, frame.x), max(c.y, frame.y)
        x2, y2 = min(c.x2, frame.x2), min(c.y2, frame.y2)
        if x2 - x < 1 or y2 - y < 1:
            raise ValidationError({"area_id": ["That area is not in this view."]})
        return area, margin, snaps.Crop(x, y, x2 - x, y2 - y)

    @action(detail=True, methods=["post"], url_path="back-link")
    def back_link(self, request, pk=None):
        """An area's or label's **Back button**: a label on the plan the
        shape opens that opens this plan back. ``{"kind": "area" | "label",
        "id", "on": true, "target_id", "text"}`` makes it (or moves it to
        ``target_id``, or renames it); ``"on": false`` deletes it. On a live
        view the label is written on the view's source, top-left inside the
        crop, so the view shows it. Needs change on this plan and on the
        target (its source, for a view). Answers ``{"back_label"}``."""
        from audit.context import cause
        from auth_api import rbac

        from . import floor_plan_snapshots as snaps
        from .serializers import _back_label_ref
        from .topology_views import _uuid_param

        tenant = self._tenant_or_403()
        here = self.get_object()
        self._orphan(here)
        plan, _crop = self._resolved(here, "change")
        if not rbac.restrict_queryset(
            FloorPlan.objects.filter(pk=here.pk), request.user, tenant, "floorplan", "change",
        ).exists():
            raise PermissionDenied("You may not change this plan.")
        body = request.data if hasattr(request.data, "get") else {}
        kind = body.get("kind")
        if kind not in ("area", "label"):
            raise ValidationError({"kind": ["area or label."]})
        sid = _uuid_param({"id": body.get("id")}, "id")
        rel, slug = (plan.areas, "floorplanarea") if kind == "area" \
            else (plan.labels, "floorplanlabel")
        shape = rbac.restrict_queryset(
            rel.filter(pk=sid), request.user, tenant, slug, "view"
        ).first() if sid else None
        if shape is None:
            raise ValidationError({"id": ["Unknown area or label on this plan. Save it first."]})
        existing = list(FloorPlanLabel.objects.filter(
            pair_id=shape.pk, floor_plan__tenant=tenant
        ).select_related("floor_plan"))

        def may_change(p):
            return rbac.restrict_queryset(
                FloorPlan.objects.filter(pk=p.pk), request.user, tenant, "floorplan", "change",
            ).exists()

        if not body.get("on"):
            for lb in existing:
                if not may_change(lb.floor_plan):
                    raise PermissionDenied(f"You may not change {lb.floor_plan.name}.")
            with transaction.atomic(), cause(f"Back button of {shape}"[:255]):
                for lb in existing:
                    lb.delete()
            return Response({"back_label": None})

        tid = _uuid_param({"target_id": body.get("target_id")}, "target_id")
        target = FloorPlan.objects.filter(tenant=tenant, pk=tid).first() if tid else None
        if target is None or not rbac.restrict_queryset(
            FloorPlan.objects.filter(pk=target.pk), request.user, tenant, "floorplan", "view",
        ).exists():
            raise ValidationError({"target_id": ["Unknown floor plan."]})
        if target.pk in (here.pk, plan.pk):
            raise ValidationError({"target_id": ["Pick another plan than this one."]})
        if not may_change(target):
            raise PermissionDenied(f"You may not change {target.name}.")
        self._orphan(target)
        dst, crop = self._resolved(target, "change")
        if snaps.is_view(target) and not may_change(dst):
            raise PermissionDenied(f"You may not change {dst.name}.")
        text = body.get("text")
        text = text.replace("\r\n", "\n").strip() if isinstance(text, str) else ""
        if len(text) > 500:
            raise ValidationError({"text": ["At most 500 characters."]})
        here_name = here.name if not here.stack_id or here.stack.name == here.name \
            else f"{here.stack.name} · {here.name}"
        keep = next((lb for lb in existing if lb.floor_plan_id == dst.pk), None)
        with transaction.atomic(), cause(f"Back button of {shape}"[:255]):
            for lb in existing:
                if lb is not keep:
                    lb.delete()
            if keep is not None:
                keep.opens = here
                keep.shown_in = target if snaps.is_view(target) else None
                if text:
                    keep.text = text
                keep.save()
            else:
                ox, oy = (crop.x, crop.y) if crop is not None else (0, 0)
                bx, by = ox + 0.5, oy + 0.5
                # A view made from a room dims what lies outside it: the
                # button goes just inside the room's outline instead.
                area = snaps.following(target, dst) if crop is not None else None
                spot = snaps.inside_corner(snaps.area_outline(area)) if area else None
                if spot is not None:
                    bx, by = spot
                # The back button looks like the button that leads there; an
                # area's gets a size that reads on the target at fit zoom. A
                # copied size is held to the target too: a plate made for a
                # 300 m campus would swamp an 80-cell room.
                span = min(crop.w, crop.h) if crop is not None \
                    else min(dst.grid_width, dst.grid_height)
                fit = int(min(5000, max(300, span * (dst.cell_mm or 600) * 0.03)))
                if isinstance(shape, FloorPlanLabel):
                    style = {f: getattr(shape, f) for f in (
                        "font_mm", "weight", "color", "plate", "plate_color")}
                    style["font_mm"] = max(300, min(style["font_mm"] or 300, fit))
                else:
                    style = {"font_mm": fit}
                style.setdefault("plate", True)
                FloorPlanLabel.objects.create(
                    floor_plan=dst, text=text or f"Back to {here_name}"[:500],
                    x=min(bx, max(dst.grid_width - 1, 0)),
                    y=min(by, max(dst.grid_height - 1, 0)),
                    **style,
                    opens=here, pair_id=shape.pk,
                    shown_in=target if snaps.is_view(target) else None,
                    z=(dst.labels.order_by("-z").values_list("z", flat=True).first() or 0) + 1,
                )
        return Response({"back_label": _back_label_ref({"request": request}, shape)})

    @action(detail=True, methods=["post"], url_path="unlink")
    def unlink(self, request, pk=None):
        """Turn a live view into an independent copy of what it shows now:
        the same plan (id, address, floor), holding copies of the source's
        objects inside the crop and its own cut of the background. Needs
        change on the view and view on the source. Cannot be undone."""
        from audit.context import cause

        from . import floor_plan_snapshots as snaps

        plan = self.get_object()
        if not snaps.is_view(plan):
            raise ValidationError({"detail": "This plan is not a view."})
        if plan.source_id is not None:
            self._resolved(plan)
        label = plan.source.name if plan.source_id else "a deleted plan"
        with transaction.atomic(), cause(f"Unlinked from {label}"[:255]):
            crossing = snaps.unlink(plan)
        plan.refresh_from_db()
        data = FloorPlanSerializer(plan, context=self.get_serializer_context()).data
        return Response({**data, "crossing": crossing})

    @action(detail=True, methods=["post"], url_path="clone")
    def clone(self, request, pk=None):
        """Copy the plan with everything drawn on it: tiles (their object
        links included), trays (geometry only - the cables routed through the
        originals stay where they are), raised-floor areas and walls. The
        copy lands in the same location (or site-wide, at the same site) as
        "<name> copy", a floor plan of its own (move it into another with
        ``move/``)."""
        import os

        from django.core.files.base import ContentFile
        from django.db import transaction

        from auth_api import rbac

        tenant = self._tenant_or_403()
        if not rbac.has_action(request.user, tenant, "floorplan", "add"):
            return Response({"detail": "Not allowed."}, status=drf_status.HTTP_403_FORBIDDEN)
        src = self.get_object()
        self._orphan(src)
        maxlen = FloorPlan._meta.get_field("name").max_length or 128
        base = f"{src.name} copy"[:maxlen]
        name, n = base, 2
        from .floor_stacks import name_clash

        while FloorPlan.objects.filter(
            tenant=tenant, site_id=src.site_id, location=src.location, name=name
        ).exists() or name_clash(tenant.pk, src.site_id, src.location_id, name):
            suffix = f" {n}"
            name = base[: maxlen - len(suffix)] + suffix
            n += 1
        skip = {"id", "numid", "name", "background_image", "created_at", "updated_at",
                "stack", "floor_order", "base_map"}
        from . import floor_plan_snapshots as snaps

        if snaps.is_view(src):
            # A copy of a view copies what it shows from its source.
            root, crop = self._resolved(src)
            with transaction.atomic():
                stack = FloorPlanStack.objects.create(
                    tenant=tenant, site_id=src.site_id, location=src.location, name=name,
                )
                dst, _crossing = snaps.make_snapshot(
                    root, crop, name=name, mode="copy", stack=stack
                )
            return Response(
                FloorPlanSerializer(dst, context=self.get_serializer_context()).data,
                status=drf_status.HTTP_201_CREATED,
            )
        with transaction.atomic():
            stack = FloorPlanStack.objects.create(
                tenant=tenant, site_id=src.site_id, location=src.location, name=name,
            )
            dst = FloorPlan(
                tenant=tenant, site_id=src.site_id, location=src.location, name=name,
                stack=stack,
            )
            for f in FloorPlan._meta.concrete_fields:
                if f.name in skip or f.name in ("tenant", "site", "location"):
                    continue
                setattr(dst, f.attname, getattr(src, f.attname))
            if src.background_image:
                src.background_image.open("rb")
                dst.background_image.save(
                    os.path.basename(src.background_image.name),
                    ContentFile(src.background_image.read()),
                    save=False,
                )
            # A map of its own: updating the clone's leaves the original's.
            from .floor_plan_layers import copy_map

            copy_map(src, dst)
            dst.save()
            dst.tags.set(tags_of(src))
            # Areas before walls: a wall made from an area stays linked to
            # the clone's copy of it.
            # Trays before tiles: a device on a tray hangs on the clone's.
            area_ids: dict = {}
            tray_ids: dict = {}
            for rel in ("trays", "tiles", "raised_floor_areas", "areas", "walls", "labels"):
                for obj in getattr(src, rel).all():
                    old_pk = obj.pk
                    obj.pk = None
                    obj.id = None
                    obj.floor_plan = dst
                    if rel == "labels":
                        # The clone's labels open what the original's do,
                        # but none is another plan's back label.
                        obj.pair_id = None
                    if rel == "walls":
                        obj.source_area_id = area_ids.get(obj.source_area_id)
                    if rel == "tiles":
                        # A cloned riser is unpaired: its pair stays the
                        # original's.
                        obj.riser_to_id = None
                        obj.mount_tray_id = tray_ids.get(obj.mount_tray_id)
                    obj.save()
                    if rel == "trays":
                        tray_ids[old_pk] = obj.pk
                    if rel == "areas":
                        area_ids[old_pk] = obj.pk
            _clone_drawing(src, dst)
        return Response(
            FloorPlanSerializer(dst, context=self.get_serializer_context()).data,
            status=drf_status.HTTP_201_CREATED,
        )

    # ── CAD drawing (one per plan; api/cad_render.py) ──────────────────────

    def _drawing_or_404(self, plan):
        from .models import FloorPlanDrawing

        d = FloorPlanDrawing.objects.filter(floor_plan=plan, tenant=plan.tenant).first()
        if d is None:
            raise NotFound("This plan has no drawing.")
        d.floor_plan = plan
        return d

    def _drawing_response(self, d, status=200):
        from .serializers import FloorPlanDrawingSerializer

        return Response(
            FloorPlanDrawingSerializer(d, context=self.get_serializer_context()).data,
            status=status,
        )

    @action(detail=True, methods=["get", "post", "patch", "delete"], url_path="drawing")
    def drawing(self, request, pk=None):
        """The plan's CAD drawing.

        GET: the drawing (404 when none). POST (multipart ``file``): upload a
        DXF, or a DWG when a converter is set up; replaces any drawing and
        queues processing (202). PATCH: placement - ``x_mm``, ``y_mm``,
        ``rotation``, ``opacity``, ``hidden_layers``, ``hide_text``. DELETE:
        remove the drawing and its files."""
        from . import cad_render
        from .serializers import FloorPlanDrawingPlacementSerializer

        plan = self.get_object()
        if request.method == "GET":
            from . import floor_plan_snapshots as snaps

            if snaps.is_view(plan):
                src, crop = self._resolved(plan)
                body = snaps.view_drawing(
                    plan, src, crop, self.get_serializer_context()
                ) if crop is not None else None
                if body is None:
                    raise NotFound("This plan has no drawing.")
                return Response(body)
            return self._drawing_response(self._drawing_or_404(plan))
        self._not_on_view(plan, "The drawing")
        if request.method == "POST":
            return self._drawing_upload(request, plan)
        d = self._drawing_or_404(plan)
        if request.method == "DELETE":
            d.delete()
            return Response(status=drf_status.HTTP_204_NO_CONTENT)
        ser = FloorPlanDrawingPlacementSerializer(
            data=request.data, context={"layers": d.layers}
        )
        ser.is_valid(raise_exception=True)
        d.placement = {
            **cad_render.default_placement(d.layers or [], d.placement),
            **(d.placement or {}),
            **ser.validated_data,
        }
        d.save(update_fields=["placement", "updated_at"])
        return self._drawing_response(d)

    def _drawing_upload(self, request, plan):
        import os

        from django.db import transaction

        from . import cad_render
        from .models import FloorPlanDrawing

        f = request.FILES.get("file")
        if f is None:
            return Response({"file": ["Choose a DXF or DWG file."]}, status=400)
        if f.size > cad_render.MAX_UPLOAD_BYTES:
            return Response({"file": ["The file is over the 50 MB limit."]}, status=400)
        head = f.read(64)
        f.seek(0)
        kind = cad_render.detect_kind(f.name, head)
        if kind is None:
            return Response(
                {"file": ["Not a DXF or DWG drawing (the name and the contents must agree)."]},
                status=400,
            )
        if kind == "dwg":
            try:
                cad_render.converter()
            except cad_render.ConverterUnavailable as exc:
                return Response({"file": [str(exc)], "code": "converter_missing"}, status=400)
        name = os.path.basename(f.name)[:255]
        with transaction.atomic():
            d = (
                FloorPlanDrawing.objects.select_for_update()
                .filter(floor_plan=plan, tenant=plan.tenant).first()
            )
            stale = []
            if d is None:
                d = FloorPlanDrawing(tenant=plan.tenant, floor_plan=plan)
            else:
                stale = [n for n in (d.source.name, d.rendered.name) if n]
                stale += [v.get("file") for v in (d.variants or {}).values() if v.get("file")]
            d.source.save(name, f, save=False)
            d.source_name = name
            d.source_kind = kind
            d.source_bytes = f.size
            d.status = "queued"
            d.error = ""
            d.units = ""
            d.units_mm_per_unit = None
            # A new file's points are not the old one's, and its units may
            # be right this time.
            d.units_override = ""
            d.calibration = None
            d.extents = None
            d.layers = []
            d.rendered = ""
            d.rendered_bytes = d.rendered_elements = 0
            d.simplified = []
            d.skipped = {}
            d.variants = {}
            d.processed_at = None
            d.save()
            transaction.on_commit(lambda: cad_render.delete_names(stale))
            cad_render.enqueue(d.pk, d.source.name)
        d.floor_plan = plan
        return self._drawing_response(d, status=drf_status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="drawing/reprocess")
    def drawing_reprocess(self, request, pk=None):
        """Process the uploaded file again (after a converter was installed,
        or the queue was down). 202; 200 with the drawing as it is while a
        run is already queued, so repeated requests queue one job."""
        from django.db import transaction

        from . import cad_render
        from .models import FloorPlanDrawing

        plan = self.get_object()
        self._not_on_view(plan, "The drawing")
        d = self._drawing_or_404(plan)
        if d.source_kind == "dwg":
            try:
                cad_render.converter()
            except cad_render.ConverterUnavailable as exc:
                return Response({"detail": str(exc), "code": "converter_missing"}, status=400)
        with transaction.atomic():
            d = FloorPlanDrawing.objects.select_for_update().get(pk=d.pk)
            # A run queued longer than a job may take was lost; queue again.
            if d.status == "queued" and cad_render.in_flight(d.updated_at.isoformat()):
                d.floor_plan = plan
                return self._drawing_response(d)
            d.status = "queued"
            d.error = ""
            d.save(update_fields=["status", "error", "updated_at"])
            cad_render.enqueue(d.pk, d.source.name)
        d.floor_plan = plan
        return self._drawing_response(d, status=drf_status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post", "delete"], url_path="drawing/calibrate")
    def drawing_calibrate(self, request, pk=None):
        """POST ``{"a": [x, y], "b": [x, y], "distance_mm": n}`` - two points
        in the SVG's viewBox units and the real distance between them - sets
        the scale; DELETE goes back to the file's units."""
        from . import cad_render
        from .serializers import FloorPlanDrawingCalibrationSerializer

        plan = self.get_object()
        self._not_on_view(plan, "The drawing")
        d = self._drawing_or_404(plan)
        if request.method == "DELETE":
            d.calibration = None
        else:
            if d.status != "ready":
                return Response({"detail": "The drawing is not processed yet."}, status=409)
            ser = FloorPlanDrawingCalibrationSerializer(
                data=request.data, context={"size": cad_render.size_units(d)}
            )
            ser.is_valid(raise_exception=True)
            v = ser.validated_data
            d.calibration = {
                "a": list(v["a"]), "b": list(v["b"]), "distance_mm": v["distance_mm"],
                "mm_per_unit": v["mm_per_unit"],
            }
        d.save(update_fields=["calibration", "updated_at"])
        return self._drawing_response(d)

    @extend_schema(
        summary="Set the units the drawing is in",
        request=FloorPlanDrawingUnitsSerializer,
        responses={
            200: OpenApiResponse(
                response=OpenApiTypes.OBJECT,
                description="The drawing, as GET …/drawing/ returns it.",
            ),
        },
    )
    @action(detail=True, methods=["post", "delete"], url_path="drawing/units")
    def drawing_units(self, request, pk=None):
        """POST ``{"units": "m"}`` (mm, cm, m, in, ft) says what the drawing
        is really drawn in when the file's units are wrong, and drops any
        calibration - the newer choice wins; ``null`` or DELETE trusts the
        file again. A calibration made afterwards still wins over it."""
        plan = self.get_object()
        self._not_on_view(plan, "The drawing")
        d = self._drawing_or_404(plan)
        if request.method == "DELETE":
            units = None
        else:
            ser = FloorPlanDrawingUnitsSerializer(data=request.data)
            ser.is_valid(raise_exception=True)
            units = ser.validated_data["units"]
        d.units_override = units or ""
        fields = ["units_override", "updated_at"]
        if units:
            d.calibration = None
            fields.append("calibration")
        d.save(update_fields=fields)
        return self._drawing_response(d)

    @action(detail=True, methods=["post"], url_path="drawing/fit-grid")
    def drawing_fit_grid(self, request, pk=None):
        """Size the grid to the drawing: the drawing moves to the plan's
        origin and the grid becomes the cells that cover it. Optional
        ``cell_mm`` sets the cell size first. 400 with ``min_cell_mm`` when
        the drawing needs more than ``FLOOR_PLAN_MAX_GRID`` cells a side."""
        from django.db import transaction

        from . import cad_render
        from .models import FLOOR_PLAN_MAX_GRID

        plan = self.get_object()
        self._not_on_view(plan, "The drawing")
        d = self._drawing_or_404(plan)
        if d.status != "ready" or not d.extents:
            return Response({"detail": "The drawing is not processed yet."}, status=409)
        cell = plan.cell_mm
        if "cell_mm" in request.data:
            try:
                cell = int(request.data.get("cell_mm"))
            except (TypeError, ValueError):
                return Response({"cell_mm": ["A whole number of millimetres."]}, status=400)
            if not 50 <= cell <= 5000:
                return Response({"cell_mm": ["Between 50 and 5000 mm."]}, status=400)
        f = cad_render.fit(d, cell)
        if not f["fits"]:
            return Response(
                {"detail": f"The drawing needs cells of at least {f['min_cell_mm']} mm "
                           f"to fit {FLOOR_PLAN_MAX_GRID} cells.",
                 "min_cell_mm": f["min_cell_mm"]},
                status=400,
            )
        with transaction.atomic():
            plan.cell_mm = cell
            plan.grid_width = f["grid_width"]
            plan.grid_height = f["grid_height"]
            plan.save()
            d.placement = {**(d.placement or {}), "x_mm": 0, "y_mm": 0}
            d.save(update_fields=["placement", "updated_at"])
        d.floor_plan = plan
        return Response({
            "floor_plan": FloorPlanSerializer(plan, context=self.get_serializer_context()).data,
            "drawing": self._drawing_response(d).data,
        })

    @action(detail=True, methods=["get"], url_path="drawing/loops")
    def drawing_loops(self, request, pk=None):
        """The smallest closed shape of the drawing round the plan point
        ``?x=&y=`` (in cells), for Detect outline: ``{"points": [[x, y],
        ...], "layer"}`` in cells, its corners the drawing's own (at most
        200). 404 when no closed shape of a shown layer holds the point;
        409 until the drawing is processed. Read from the processed
        drawing, cached per render (api.cad_loops)."""
        import math

        from . import cad_loops

        plan = self.get_object()
        self._not_on_view(plan, "The drawing")
        d = self._drawing_or_404(plan)
        if d.status != "ready" or not d.rendered or not d.extents:
            return Response({"detail": "The drawing is not processed yet."}, status=409)
        point = []
        for key in ("x", "y"):
            try:
                v = float(request.query_params.get(key, ""))
            except (TypeError, ValueError):
                v = math.nan
            if not math.isfinite(v) or abs(v) > 100_000:
                return Response({key: ["A number of cells."]}, status=400)
            point.append(v)
        try:
            found = cad_loops.pick(d, plan.cell_mm, point[0], point[1])
        except OSError:
            return Response({"detail": "The drawing's file is missing."}, status=409)
        if found is None:
            raise NotFound("No closed shape here.")
        return Response(found)

    @action(detail=True, methods=["get", "post"], url_path="drawing/render")
    def drawing_render(self, request, pk=None):
        """A server render with layers left out, for drawings too large to
        toggle in the browser. POST ``{"hidden_layers": [...], "hide_text":
        bool}`` returns the cached render (200) or queues one (202); GET
        ``?key=`` reports on it."""
        from . import cad_render
        from . import floor_plan_snapshots as snaps
        from .serializers import FloorPlanDrawingPlacementSerializer

        plan = self.get_object()
        src, crop = self._resolved(plan)
        d = self._drawing_or_404(src)
        if d.status != "ready":
            return Response({"detail": "The drawing is not processed yet."}, status=409)
        clip = None
        if crop is not None:
            cut = snaps.drawing_clip(d, src.cell_mm, crop)
            if cut is None:
                raise NotFound("This plan has no drawing.")
            clip = cut[0]
        if request.method == "GET":
            key = request.query_params.get("key", "")
            entry = (d.variants or {}).get(key)
            if entry is None:
                raise NotFound("No such render.")
            return Response(self._variant_body(key, entry))
        ser = FloorPlanDrawingPlacementSerializer(
            data={k: v for k, v in (request.data or {}).items()
                  if k in ("hidden_layers", "hide_text")},
            context={"layers": d.layers},
        )
        ser.is_valid(raise_exception=True)
        hidden = ser.validated_data.get("hidden_layers", [])
        hide_text = ser.validated_data.get("hide_text", False)
        try:
            key, entry, queued = cad_render.request_variant(d, hidden, hide_text, clip)
        except cad_render.TooManyRenders:
            return Response(
                {"detail": "Other renders of this drawing are still queued. Try again shortly."},
                status=drf_status.HTTP_429_TOO_MANY_REQUESTS,
            )
        return Response(
            self._variant_body(key, entry),
            status=drf_status.HTTP_202_ACCEPTED if queued else 200,
        )

    @staticmethod
    def _variant_body(key, entry):
        from django.core.files.storage import default_storage

        name = entry.get("file") or ""
        return {
            "key": key,
            "status": entry.get("status"),
            "error": entry.get("error", ""),
            "url": default_storage.url(name) if name and entry.get("status") == "ready" else None,
            "bytes": entry.get("bytes", 0),
            "elements": entry.get("elements", 0),
            "simplified": entry.get("simplified", []),
            "hidden_layers": entry.get("hidden_layers", []),
            "hide_text": entry.get("hide_text", False),
        }

    @floor_plan_pdf.pdf_schema
    @action(detail=True, methods=["post"], url_path="export/pdf")
    def export_pdf(self, request, pk=None):
        """The plan as the page drew it, its CAD drawing under it, on one
        sheet of paper (api.floor_plan_pdf)."""
        return floor_plan_pdf.export_pdf(request, self.get_object())

    @floor_plan_pdf.pdf_file_schema
    @action(detail=True, methods=["get"], url_path=r"export/pdf/(?P<token>[A-Za-z0-9_-]+)")
    def export_pdf_file(self, request, pk=None, token=None):
        """The PDF an ``export/pdf/?print=1`` kept, behind its print link."""
        return floor_plan_pdf.export_pdf_file(request, self.get_object(), token)

    @floor_plan_report.report_schema
    @action(detail=True, methods=["post"], url_path="export/report")
    def export_report(self, request, pk=None):
        """The view, floor, room or building as one PDF report: plan sheets,
        cable schedule, inventory and ports (api.floor_plan_report)."""
        return floor_plan_report.export_report(
            request, self.get_object(), self._tenant_or_403(), self._resolved
        )

    @floor_plan_report.tables_schema
    @action(detail=True, methods=["post"], url_path="export/report/tables")
    def export_report_tables(self, request, pk=None):
        """The report's tables as JSON, for its CSV and XLSX."""
        return floor_plan_report.export_tables(
            request, self.get_object(), self._tenant_or_403(), self._resolved
        )

    @floor_plan_report.report_file_schema
    @action(detail=True, methods=["get"],
            url_path=r"export/report/(?P<token>[A-Za-z0-9_-]{24,64})")
    def export_report_file(self, request, pk=None, token=None):
        """The report a ``export/report/?print=1`` kept, behind its link."""
        return floor_plan_report.export_report_file(request, self.get_object(), token)

    @action(detail=False, methods=["get"], url_path="drawing-support")
    def drawing_support(self, request):
        """What uploads the server takes: DXF always, DWG when a converter is
        set up (``message`` says why not), and the size cap."""
        from . import cad_render

        return Response({
            **cad_render.converter_status(),
            "dxf": True,
            "max_upload_bytes": cad_render.MAX_UPLOAD_BYTES,
        })

    @action(detail=True, methods=["get"], url_path="state")
    def state(self, request, pk=None):
        """Live per-tile metrics for linked objects, keyed by tile id.

        Rack tiles → space (used_units/u_height), power and cooling rollups,
        and the worst monitoring status across the rack's devices' IPs;
        device tiles → object status + monitoring rollup. The canvas
        polls/refetches this to paint overlays without re-reading the whole
        plan. Only the tiles the reader may view whose object they may view
        are answered (#453)."""
        from django.utils import timezone

        from auth_api import rbac
        from monitoring.models import CheckState
        from monitoring.rollup import worst_status

        from . import floor_plan_snapshots as snaps
        from .floor_plan_placement import TileLinks

        plan = self.get_object()
        src, crop = self._resolved(plan)
        tenant = _get_active_tenant(request)
        tiles = list(rbac.restrict_queryset(
            src.tiles.exclude(rack=None, device=None, cabinet=None).select_related(
                "rack", "device__status"
            ),
            request.user, tenant, "floorplantile", "view",
        ))
        links = TileLinks(request.user, tenant)
        links.prime(tiles)
        tiles = [t for t in tiles if not links.hidden(t)]
        if crop is not None:
            tiles = [t for t, _edge in snaps.in_crop("tiles", tiles, crop)]
        rack_ids = {t.rack_id for t in tiles if t.rack_id}
        # The racks with what their figures read (api.capacity): the poll
        # costs the same however many devices the plan holds.
        racks = {
            r.id: r
            for r in Rack.objects.filter(id__in=rack_ids).prefetch_related(
                capacity.racked_devices_prefetch(), "power_feeds", "cooling_feeds"
            )
        }
        cabinets = {
            c.id: c
            for c in Cabinet.objects.filter(
                id__in={t.cabinet_id for t in tiles if t.cabinet_id}
            ).prefetch_related("devices", "rails")
        }

        # Monitoring rollup: device → its IPs' check states, worst wins;
        # a rack or cabinet rolls up the worst across its devices.
        device_ids = {t.device_id for t in tiles if t.device_id}
        rack_devices: dict = {}
        for r in racks.values():
            rack_devices[r.id] = [d.id for d in r.devices.all()]
            device_ids.update(rack_devices[r.id])
        cabinet_devices = {c.id: [d.id for d in c.devices.all()] for c in cabinets.values()}
        for ids in cabinet_devices.values():
            device_ids.update(ids)
        ip_to_device = dict(
            IPAddress.objects.filter(
                assigned_device_id__in=device_ids
            ).values_list("id", "assigned_device_id")
        )
        statuses_by_device: dict = {}
        for ip_id, st in CheckState.objects.filter(
            target_ip_id__in=ip_to_device
        ).values_list("target_ip_id", "status"):
            statuses_by_device.setdefault(ip_to_device[ip_id], []).append(st)

        def device_check(device_id):
            return worst_status(statuses_by_device.get(device_id, []))

        rs = RackSerializer()
        out = {}
        for t in tiles:
            if t.rack_id and t.rack_id in racks:
                rack = racks[t.rack_id]
                checks = [device_check(d) for d in rack_devices[rack.id]]
                out[str(t.id)] = {
                    "kind": "rack",
                    "used_units": rs.get_used_units(rack),
                    "u_height": rack.u_height,
                    "power": rs.get_power(rack),
                    "cooling": rs.get_cooling(rack),
                    "total_weight_kg": rs.get_total_weight_kg(rack),
                    "max_weight_kg": rs.get_max_weight_kg(rack),
                    "device_count": len(rack_devices[rack.id]),
                    "check": worst_status(s for s in checks if s),
                }
            elif t.cabinet_id and t.cabinet_id in cabinets:
                checks = [device_check(d) for d in cabinet_devices[t.cabinet_id]]
                out[str(t.id)] = {
                    "kind": "cabinet",
                    "device_count": len(cabinet_devices[t.cabinet_id]),
                    "rail_count": len(cabinets[t.cabinet_id].rails.all()),
                    "check": worst_status(s for s in checks if s),
                }
            elif t.device_id and t.device is not None:
                out[str(t.id)] = {
                    "kind": "device",
                    "status": t.device.status.name if t.device.status else None,
                    "check": device_check(t.device_id),
                }
        return Response({"as_of": timezone.now().isoformat(), "tiles": out})

    @action(detail=True, methods=["patch"], url_path="view-defaults")
    def view_defaults(self, request, pk=None):
        """Change some of the plan's view defaults (``state``) and keep the
        rest: ``{"show_3d_ceiling": true, "shell_3d": "xray"}``; ``null``
        removes a key. Merged into the stored object in one statement, so
        editors changing different keys never undo each other. Needs change
        on the plan. Answers ``{"state": {...}}``, the whole merged object.
        One change-log entry with the changed keys only."""
        from . import floor_plan_view_defaults as vd

        plan = self.get_object()
        put, drop = vd.validate_patch(request.data)
        with transaction.atomic():
            try:
                old, new = vd.merge(plan, put, drop)
            except ValidationError as e:
                raise ValidationError({"state": e.detail}) from None
            self._assert_bulk_write_in_site_scope([plan.pk])
            vd.log_change(plan, old, new)
        return Response({"state": new})

    @action(detail=True, methods=["get"], url_path="contents")
    def contents(self, request, pk=None):
        """Everything the 2D editor draws, in one read: every tile, tray, wall,
        raised-floor area, drawn area (``areas``: rooms, locations) and label
        of the plan, unpaginated, each kind narrowed to
        the rows the reader may view (as its own list endpoint narrows them).
        Rows keep their list-endpoint shape. ``version`` is the newest
        ``updated_at`` across them (null for an empty plan). The query count
        stays flat however many rows the plan holds."""
        plan = self.get_object()
        src, crop = self._resolved(plan)
        view = plan if crop is not None and plan.pk != src.pk else None
        return Response(
            plan_contents(request, _get_active_tenant(request), src, crop, view=view)
        )

    @action(detail=True, methods=["get"], url_path="placeable")
    def placeable(self, request, pk=None):
        """What the editor's Place picker offers: the devices, racks and
        cabinets of the plan's site the reader may view, ranked (``rank`` 0:
        in ``?near_room=`` or ``?near_location=`` - the area near the pointer; 1: in
        the floor's location or one inside it - on a site-wide floor, the
        location of the near room; 2: the rest of the site), each
        with its room and where it is already placed. ``?q=`` filters by
        name, ``?kind=device,rack,cabinet`` by kind, ``?unplaced=1`` keeps the
        floor's objects placed on no plan (``&include_here=1``: on no other
        plan, those on this one last); ``?limit=`` (default 50, at most
        200). A device in a rack or a cabinet is placed with it and is not
        offered. On a plan made from the Site map a device reads
        ``gps_cell`` when its GPS position is on the grid; ``?gps=1`` keeps
        only those. ``?ids=<uuid>,...`` keeps only those objects (the far
        ends of the cables with one end here)."""
        from auth_api import rbac

        from .floor_plan_placement import PLACEABLE, PLACEABLE_MAX, placeable
        from .topology_views import _uuid_list_param, _uuid_param

        plan = self.get_object()
        src, crop = self._resolved(plan)
        tenant = self._tenant_or_403()
        params = request.query_params
        near_room = near_location = None
        room_id = _uuid_param(params, "near_room")
        if room_id:
            near_room = rbac.restrict_queryset(
                Room.objects.filter(tenant=tenant, pk=room_id).select_related("location"),
                request.user, tenant, "room", "view",
            ).first()
        loc_id = _uuid_param(params, "near_location")
        if loc_id:
            near_location = rbac.restrict_queryset(
                Location.objects.filter(tenant=tenant, pk=loc_id),
                request.user, tenant, "location", "view",
            ).first()
        kinds = {k for k in (params.get("kind") or "").split(",") if k in PLACEABLE}
        try:
            limit = max(1, min(PLACEABLE_MAX, int(params.get("limit") or 50)))
        except ValueError:
            limit = 50
        rows = placeable(
            plan, request.user, tenant,
            q=(params.get("q") or "").strip()[:128],
            kinds=kinds or None,
            near_room=near_room,
            near_location=near_location,
            unplaced=params.get("unplaced") in ("1", "true"),
            include_here=params.get("include_here") in ("1", "true"),
            limit=limit,
            view=(src, crop) if crop is not None else None,
            gps_only=params.get("gps") in ("1", "true"),
            ids=_uuid_list_param(params, "ids", limit=PLACEABLE_MAX) or None,
        )
        return Response({"results": rows})

    @action(detail=True, methods=["post"], url_path="assign-rooms")
    def assign_rooms(self, request, pk=None):
        """Rooms from the areas drawn on this floor - never set by placing.
        ``{"dry_run": true}`` (or no ``apply``) lists each placed device,
        rack or cabinet whose tile stands in a room's area while it names
        another room, with ``can_change``. ``{"apply": [{"kind", "id"}]}`` sets
        the room of those listed ones the user may change - each write
        validated and recorded in the change log like an edit of the object -
        and answers ``{"applied", "skipped", "objects"}``."""
        from . import floor_plan_snapshots as snaps
        from .floor_plan_placement import room_mismatches

        plan = self.get_object()
        src, crop = self._resolved(plan)
        tenant = self._tenant_or_403()

        def mismatches():
            rows = room_mismatches(src, request.user, tenant)
            if crop is None:
                return rows
            shown = {str(t.pk) for t, _e in snaps.in_crop("tiles", src.tiles.all(), crop)}
            return [r for r in rows if r["tile_id"] in shown]

        found = mismatches()
        apply = request.data.get("apply")
        if request.data.get("dry_run") in (True, "true", "1", 1) or apply is None:
            return Response({"objects": found})
        if not isinstance(apply, list):
            raise ValidationError({"apply": "A list of {kind, id}."})
        by_key = {(r["kind"], r["id"]): r for r in found}
        serializers_for = {
            "device": (Device, DeviceSerializer),
            "rack": (Rack, RackSerializer),
            "cabinet": (Cabinet, CabinetSerializer),
        }
        applied, skipped = [], []
        with transaction.atomic():
            for item in apply:
                key = (item.get("kind"), str(item.get("id"))) if isinstance(item, dict) \
                    else (None, None)
                row = by_key.get(key)
                if row is None:
                    skipped.append({"kind": key[0], "id": key[1],
                                    "reason": "Not in a room's area here."})
                    continue
                if not row["can_change"]:
                    skipped.append({"kind": key[0], "id": key[1],
                                    "reason": "You may not change it."})
                    continue
                model, ser_cls = serializers_for[row["kind"]]
                obj = model.objects.get(tenant=tenant, pk=row["id"])
                ser = ser_cls(
                    obj, data={"room_id": row["area_room"]["id"]}, partial=True,
                    context={"request": request},
                )
                if not ser.is_valid():
                    skipped.append({"kind": key[0], "id": key[1],
                                    "reason": "; ".join(
                                        str(m) for v in ser.errors.values()
                                        for m in (v if isinstance(v, list) else [v])
                                    )})
                    continue
                ser.save()
                applied.append({"kind": row["kind"], "id": row["id"],
                                "room": row["area_room"]})
        return Response({
            "applied": applied,
            "skipped": skipped,
            "objects": mismatches(),
        })

    # `route` is a POST (it carries a body) but computes only - view, not change.
    # `drawing_render` asks for a cached server render with layers hidden:
    # what a viewer toggling layers on a large drawing needs. A PDF of the
    # plan is a way of looking at it.
    rbac_action_map = {
        "route": "view",
        "cable_plan": "view",
        "cable_plan_ports": "view",
        "drawing_render": "view",
        "export_pdf": "view",
        "export_pdf_file": "view",
        "cable_schedule_pdf": "view",
        "export_report": "view",
        "export_report_tables": "view",
        "export_report_file": "view",
        "bulk": "change",
        "snap_all": "change",
        "line_up": "change",
        "fit_to_size": "change",
        # Reads of the site's objects (each by its own view grant), and room
        # writes checked per object against its own change grant.
        "placeable": "view",
        "assign_rooms": "view",
        # A snapshot reads this plan (and needs floorplan · add, checked in
        # the action); unlinking rewrites the view.
        "snapshot": "view",
        "unlink": "change",
        "from_map": "add",
        "expand": "change",
        "import_outlines": "change",
    }

    @extend_schema(
        summary="A site-wide floor plan from a view of the Site map",
        request={"multipart/form-data": FromMapRequestSerializer,
                 "application/json": FromMapRequestSerializer},
        responses={201: FloorPlanSerializer},
    )
    @action(detail=False, methods=["post"], url_path="from-map",
            parser_classes=[MultiPartParser, FormParser, ObjectJSONParser])
    def from_map(self, request):
        """A site-wide floor plan spanning ``bbox`` at true scale, with the
        browser's render of the view as its background and the site's
        building outlines inside it as areas (api/floor_plan_from_map.py)."""
        from .floor_plan_from_map import create_from_map

        return Response(create_from_map(self, request), status=drf_status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="route")
    def route(self, request, pk=None):
        """Preview the best tray route between two placed endpoints.

        Body: ``{"from": {"kind": "device"|"rack", "id": …}, "to": {…}}``.
        Pure computation - nothing is persisted; the cable ``auto-route``
        action is the writing twin. Returns the polyline (cell units), the
        trays it rides, and the estimated physical length (run + vertical
        drops + slack)."""
        from .pathfinding import (
            estimate_length_m, route_through_trays, tray_elevation_mm,
            tray_elevations, underfloor_plenum_mm,
        )

        plan = self.get_object()
        view_plan = plan
        plan, crop = self._resolved(plan)
        ends, err = _resolve_route_endpoints(plan, request.data or {})
        if err:
            return Response({"detail": err}, status=400)
        a, b, start_a, start_b = ends

        trays = list(plan.trays.all())
        # Plenum-aware drops: an underfloor run dives as deep as the raised
        # floor beneath it, not a constant.
        from .raised_floor_geometry import outline_of

        area_rects = [(outline_of(r), r.plenum_mm) for r in plan.raised_floor_areas.all()]
        # Runs crossing at different heights do not join.
        result = route_through_trays(
            a, b, [t.points for t in trays],
            elevations=tray_elevations(trays, plan.ceiling_mm, area_rects),
        )
        used = [trays[i] for i in result.tray_indexes]

        def _drop(start, tray):
            top, pole = start
            if tray is None:
                return pole
            plenum = underfloor_plenum_mm(area_rects, tray.points)
            return pole + abs(tray_elevation_mm(
                tray.level, tray.elevation_mm, plan.ceiling_mm, plenum,
            ) - top)

        drop_a = _drop(start_a, used[0] if used else None)
        drop_b = _drop(start_b, used[-1] if used else None)
        length_m = estimate_length_m(
            result.run_cells, plan.cell_mm, drop_a, drop_b
        )
        dx, dy = (-crop.x, -crop.y) if crop is not None and view_plan is not plan else (0, 0)
        return Response({
            "reachable": result.reachable,
            "points": [[round(x + dx, 3), round(y + dy, 3)] for x, y in result.points],
            "tray_ids": [str(t.id) for t in used],
            "tray_names": [t.name for t in used],
            "length_m": length_m,
            "run_m": round(result.run_cells * plan.cell_mm / 1000, 1),
            "drops_mm": [round(drop_a), round(drop_b)],
        })

    #: Objects, draft tiles and draft trays one ``cable-plan`` preview takes.
    CABLE_PLAN_OBJECTS_MAX = 64
    CABLE_PLAN_TILES_MAX = 256
    CABLE_PLAN_TRAYS_MAX = 64

    @action(detail=True, methods=["post"], url_path="cable-plan")
    def cable_plan(self, request, pk=None):
        """Preview the routes of cables on this plan - nothing is stored.

        Body (each key optional):

        - ``cable_ids``: the cables to route. Without it, ``objects``
          (``[{"kind": "device"|"rack"|"cabinet", "id"}]``, what was just
          placed) routes every cable on those objects' devices - "After
          placing" - including those leaving the floor (``off_floor``, no
          route) but not those between two of them on one tile. Without
          either: every cable with both ends placed here (at most
          ``ROUTE_MAX``, those without a stored route first; ``truncated``
          says when there were more).
        - the unsaved draft: ``positions`` (``{tile_id: {x, y, width?,
          height?}}``), ``new_tiles`` (``[{"id", x, y, width, height,
          "link_kind", "link_id"}]``, the draft's own ids), ``removed_tiles``
          (ids) and ``draft_trays`` (``[{"id", "points", "level",
          "elevation_mm"?}]``; one with a saved tray's id is that tray as
          the draft reshaped it) and ``removed_trays`` (ids of saved trays
          the draft deletes). A stored path riding a tray the draft changed
          reads ``stale``.
        - routing: ``tray_ids`` routes through only those trays;
          ``choices`` (``{cable_id: {"via": "auto"|"trays"|"suggest"|
          "direct", "tray_ids"?}}``) per cable; ``suggest_runs`` suggests a
          run for each cable no tray path serves (``cable_routing.
          plan_batch``), kept as a new tray unless ``keep_runs`` is false;
          ``run_level`` (``overhead``/``underfloor``) forces its level.

        Per cable: ``route`` (the computed path in the stored shape, or null
        with ``reason``), ``via`` (``trays``, ``suggest``, ``direct``),
        ``suggestions`` (the run keys it uses), ``path`` (the stored one, if
        any), the cable's ``length`` / ``length_unit`` / ``length_source`` /
        ``cable_version``, ``delta_mm`` (computed minus stored length),
        ``write_length`` (whether a save would fill the length without being
        asked to replace it), ``can_change``, and with ``objects`` ``far``
        (the other end's ``device_name`` and ``port``, or ``hidden``) and
        ``off_floor``. Plus ``suggestions`` (``[{"key", "level",
        "elevation_mm", "points", "run", "cable_ids"}]``; ``run`` is the new
        tray's points, null when nothing new is needed), the plan's
        ``cell_mm`` and ``scale_source`` (``assumed`` when a CAD drawing's
        scale was never set).

        A cable whose other end is placed on another floor a riser of this
        plan pairs with (``cable_ids`` or ``objects``) is routed to the
        riser: ``via`` ``riser``, its ``route`` this floor's part carrying
        ``riser`` (the riser, its pair and that floor) and the whole length
        over both floors. One that leaves the floor otherwise names the
        nearest riser in ``via_riser``.

        ``mode: "new"`` plans new cables instead (Connect to…):
        :meth:`_connect_preview`."""
        import uuid as _uuid

        from auth_api import rbac

        from .cable_routing import (
            ROUTE_MAX,
            PlanRouter,
            length_writable,
            path_data,
            plan_batch,
            route_data,
            stored_length_mm,
        )
        from .cable_scope import restrict_cables, viewable_cable_ids
        from .models import Cable, CableTermination, Device, FloorPlanCablePath

        view = self.get_object()
        plan, crop = self._resolved(view)
        tenant = self._tenant_or_403()
        body = request.data or {}
        ox, oy = (crop.x, crop.y) if crop is not None else (0, 0)
        positions = body.get("positions") or {}
        if not isinstance(positions, dict):
            raise ValidationError({"positions": "An object of tile id → {x, y}."})
        if crop is not None:
            positions = {
                k: {**v, **{key: v[key] + d for key, d in (("x", ox), ("y", oy))
                            if isinstance(v.get(key), (int, float))}}
                for k, v in positions.items() if isinstance(v, dict)
            }
        tray_ids = body.get("tray_ids")
        if tray_ids is not None and not isinstance(tray_ids, list):
            raise ValidationError({"tray_ids": "A list of tray ids."})
        choices = body.get("choices")
        if choices is None:
            choices = {}
        if not isinstance(choices, dict) or not all(
            isinstance(v, dict) for v in choices.values()
        ):
            raise ValidationError({"choices": "An object of cable id → {via, tray_ids?}."})
        run_level = body.get("run_level") or None
        if run_level not in (None, "overhead", "underfloor"):
            raise ValidationError({"run_level": "overhead or underfloor."})
        new_tiles = self._draft_tiles(request, tenant, body.get("new_tiles"), ox, oy)
        removed = body.get("removed_tiles") or []
        if not isinstance(removed, list):
            raise ValidationError({"removed_tiles": "A list of tile ids."})
        draft_trays = self._draft_trays(body.get("draft_trays"), ox, oy)
        removed_trays = body.get("removed_trays") or []
        if not isinstance(removed_trays, list) or not all(
            isinstance(t, str) for t in removed_trays
        ):
            raise ValidationError({"removed_trays": "A list of tray ids."})

        router = PlanRouter(
            plan, positions=positions, new_tiles=new_tiles, removed=removed,
            extra_trays=draft_trays, removed_trays=removed_trays,
        )
        if body.get("mode") == "new":
            return self._connect_preview(request, tenant, plan, crop, router, body, choices,
                                         run_level)
        ids = body.get("cable_ids")
        objects = body.get("objects")
        dropped: set = set()
        truncated = False

        def cables_on(device_ids) -> tuple[set, set]:
            """The tenant's cables with an end on ``device_ids``: (A ids, B ids)."""
            on = Q()
            for field in CableTermination.POINT_FIELDS:
                if field not in ("power_feed", "circuit_termination"):
                    on |= Q(**{f"{field}__device_id__in": device_ids})
            return tuple(
                set(CableTermination.objects.filter(on, end=end, cable__tenant=tenant)
                    .values_list("cable_id", flat=True))
                for end in ("A", "B")
            )

        if ids is None and objects is not None:
            dropped = self._dropped_devices(request, tenant, objects)
            a_ids, b_ids = cables_on(dropped)
            candidates = a_ids | b_ids
        elif ids is None:
            # Every cable with both ends on a device placed here.
            placed = set(router.device_tile)
            if router.rack_tile or router.cabinet_tile:
                placed.update(Device.objects.filter(
                    Q(rack_id__in=router.rack_tile) | Q(cabinet_id__in=router.cabinet_tile)
                ).values_list("id", flat=True))
            a_ids, b_ids = cables_on(placed)
            candidates = a_ids & b_ids
        else:
            if not isinstance(ids, list) or len(ids) > ROUTE_MAX:
                raise ValidationError(
                    {"cable_ids": f"A list of at most {ROUTE_MAX} cable ids."}
                )
            try:
                wanted = {_uuid.UUID(str(i)) for i in ids}
            except ValueError:
                raise ValidationError({"cable_ids": "Cable ids are UUIDs."}) from None
            candidates = set(
                Cable.objects.filter(tenant=tenant, pk__in=wanted).values_list("pk", flat=True)
            )
        visible = viewable_cable_ids(request.user, tenant, candidates)
        cables = list(
            Cable.objects.filter(pk__in=visible).select_related("status")
            .order_by("created_at", "pk")
        )
        router.prime(cables)
        if len(cables) > ROUTE_MAX:
            # Those that want a route first: a plan's many cables inside one
            # rack must not push them out.
            routed = set(
                FloorPlanCablePath.objects.filter(floor_plan=plan)
                .values_list("cable_id", flat=True)
            )
            cables.sort(key=lambda c: (not router.pairs(c), c.pk in routed))
            cables, truncated = cables[:ROUTE_MAX], True
        if dropped:
            # Not the cables between two of the objects on one tile.
            cables = [
                c for c in cables
                if router.pairs(c) or not (router.ends(c)["A"] and router.ends(c)["B"])
            ]
        changeable = set(
            restrict_cables(
                Cable.objects.filter(pk__in=[c.pk for c in cables], tenant=tenant),
                request.user, tenant, "change",
            ).values_list("pk", flat=True)
        )
        stored = {
            p.cable_id: p
            for p in rbac.restrict_queryset(
                FloorPlanCablePath.objects.filter(
                    floor_plan=plan, cable_id__in=[c.pk for c in cables]
                ),
                request.user, tenant, "floorplancablepath", "view",
            )
        }
        router.prime_paths(stored.values())
        if tray_ids is not None:
            choices = {
                str(c.pk): {"via": "trays", "tray_ids": tray_ids}
                for c in cables if str(c.pk) not in choices
            } | choices
        routes, suggestions = plan_batch(
            router, cables, choices=choices, suggest=bool(body.get("suggest_runs")),
            keep_runs=body.get("keep_runs", True) is not False, level=run_level,
        )
        far = self._far_ends(request, tenant, router, cables, dropped) if dropped else {}
        # Cables between floors: routed to a riser on each floor when the
        # other end is placed on a floor a riser of this plan pairs with.
        via_riser: dict = {}
        if ids is not None or dropped:
            other_floors: dict = {}
            seen_plans: dict = {}

            def may_view(p):
                if p.pk not in seen_plans:
                    seen_plans[p.pk] = rbac.can_act_on(request.user, tenant, "floorplan", "view", p)
                return seen_plans[p.pk]

            for cable in cables:
                if routes.get(cable.pk) is None and router.off_floor_side(cable):
                    res = router.via_riser(cable, routers=other_floors, allow=may_view)
                    if res is not None:
                        via_riser[cable.pk] = res
        out = []
        for cable in cables:
            route = routes.get(cable.pk)
            if route is None and cable.pk in via_riser:
                route = {**via_riser[cable.pk]["near"], "via": "riser"}
            have = stored_length_mm(cable)
            row = {
                "id": str(cable.pk),
                "label": str(cable),
                "length": float(cable.length) if cable.length is not None else None,
                "length_unit": cable.length_unit or "m",
                "length_source": cable.length_source,
                "cable_version": cable.updated_at.isoformat() if cable.updated_at else None,
                "can_change": cable.pk in changeable,
                "path": (
                    path_data(stored[cable.pk], stale=router.stale(stored[cable.pk]),
                              dx=-ox, dy=-oy)
                    if cable.pk in stored else None
                ),
                "route": None,
                "via": None,
                "suggestions": [],
                "reason": "",
                "delta_mm": None,
                "write_length": False,
            }
            if dropped:
                row["far"] = far.get(cable.pk, [])
                row["off_floor"] = route is None
            if route is None:
                ends = router.ends(cable)
                row["reason"] = (
                    "Both ends stand on one tile." if ends["A"] and ends["B"]
                    else "Leaves this floor." if dropped
                    else "An end is not placed on this plan."
                )
                riser = router.nearest_riser(cable)
                if riser is not None:
                    # Not routable yet (the far end is not placed on a floor
                    # a riser pairs with), but it would leave by this riser.
                    row["via_riser"] = riser.label or "Riser"
                    if dropped:
                        row["reason"] = f"Leaves this floor via {row['via_riser']}."
            else:
                row["route"] = route_data(route, dx=-ox, dy=-oy)
                row["reachable"] = route["reachable"]
                row["via"] = route["via"]
                row["suggestions"] = route.get("suggestions", [])
                if have is not None:
                    row["delta_mm"] = round(route["length_mm"] - have)
                row["write_length"] = length_writable(cable)
            out.append(row)
        drawing = getattr(plan, "drawing", None)
        return Response({
            "cables": out,
            "suggestions": [
                {
                    **s,
                    "points": [[x - ox, y - oy] for x, y in s["points"]],
                    "run": [[x - ox, y - oy] for x, y in s["run"]] if s["run"] else None,
                }
                for s in suggestions
            ],
            "truncated": truncated,
            "hidden_count": len(candidates - visible),
            "cell_mm": plan.cell_mm,
            "scale_source": drawing.scale_source if drawing is not None else None,
        })

    def _draft_tiles(self, request, tenant, raw, ox=0, oy=0) -> list:
        """``cable-plan``'s ``new_tiles``: unsaved tiles of the draft linked
        to a device, rack or cabinet of the tenant the user may view (any
        other link is left out - it routes nothing)."""
        import uuid as _uuid

        from auth_api import rbac

        from .cable_routing import draft_mounting, virtual_tile

        if raw in (None, ""):
            return []
        if not isinstance(raw, list) or len(raw) > self.CABLE_PLAN_TILES_MAX:
            raise ValidationError(
                {"new_tiles": f"A list of at most {self.CABLE_PLAN_TILES_MAX} tiles."}
            )
        from .models import Cabinet, Device, Rack

        models_ = {"device": Device, "rack": Rack, "cabinet": Cabinet}
        viewable = None if request.user.is_superuser else rbac.ViewableRows(request.user, tenant)
        out = []
        for row in raw:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                raise ValidationError({"new_tiles": "Each tile is an object with its id."})
            geo = [row.get(k) for k in ("x", "y", "width", "height")]
            if not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) for v in geo
            ) or geo[2] <= 0 or geo[3] <= 0:
                raise ValidationError({"new_tiles": "A tile needs x, y, width and height."})
            kind = row.get("link_kind")
            model = models_.get(kind)
            if model is None:
                continue
            try:
                link = _uuid.UUID(str(row.get("link_id")))
            except ValueError:
                continue
            if not model.objects.filter(tenant=tenant, pk=link).exists():
                continue
            if viewable is not None and not viewable.may_view(kind, link):
                continue
            out.append(virtual_tile(
                row["id"][:64], x=geo[0] + ox, y=geo[1] + oy, width=geo[2], height=geo[3],
                **{f"{kind}_id": link}, **draft_mounting(row),
            ))
        return out

    def _draft_trays(self, raw, ox=0, oy=0) -> list:
        """``cable-plan``'s ``draft_trays``: unsaved trays of the draft."""
        from rest_framework import serializers as drf_serializers

        from .cable_routing import virtual_tray
        from .serializers import validate_lattice_points

        if raw in (None, ""):
            return []
        if not isinstance(raw, list) or len(raw) > self.CABLE_PLAN_TRAYS_MAX:
            raise ValidationError(
                {"draft_trays": f"A list of at most {self.CABLE_PLAN_TRAYS_MAX} trays."}
            )
        out = []
        for row in raw:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                raise ValidationError({"draft_trays": "Each tray is an object with its id."})
            level = row.get("level") or "overhead"
            if level not in dict(FloorPlanTray.LEVEL_CHOICES):
                raise ValidationError({"draft_trays": f"Unknown level {level}."})
            elevation = row.get("elevation_mm")
            if elevation is not None and (
                not isinstance(elevation, int) or isinstance(elevation, bool)
            ):
                raise ValidationError({"draft_trays": "elevation_mm is whole millimetres."})
            try:
                points = validate_lattice_points(row.get("points"))
            except drf_serializers.ValidationError as exc:
                raise ValidationError({"draft_trays": exc.detail}) from None
            out.append(virtual_tray(
                row["id"][:64], points=[[x + ox, y + oy] for x, y in points],
                level=level, elevation_mm=elevation,
            ))
        return out

    def _dropped_devices(self, request, tenant, objects) -> set:
        """The devices of ``cable-plan``'s ``objects``: a device itself, the
        devices in a rack or a cabinet - the tenant's, each object one the
        user may view."""
        import uuid as _uuid

        from auth_api import rbac

        from .models import Device

        if not isinstance(objects, list) or len(objects) > self.CABLE_PLAN_OBJECTS_MAX:
            raise ValidationError(
                {"objects": f"A list of at most {self.CABLE_PLAN_OBJECTS_MAX} objects."}
            )
        viewable = None if request.user.is_superuser else rbac.ViewableRows(request.user, tenant)
        by_kind: dict = {"device": set(), "rack": set(), "cabinet": set()}
        for o in objects:
            if not isinstance(o, dict) or o.get("kind") not in by_kind:
                raise ValidationError({"objects": "Each is {kind: device|rack|cabinet, id}."})
            try:
                key = _uuid.UUID(str(o.get("id")))
            except ValueError:
                raise ValidationError({"objects": "Object ids are UUIDs."}) from None
            if viewable is None or viewable.may_view(o["kind"], key):
                by_kind[o["kind"]].add(key)
        q = Q(pk__in=by_kind["device"]) | Q(rack_id__in=by_kind["rack"]) \
            | Q(cabinet_id__in=by_kind["cabinet"])
        return set(Device.objects.filter(q, tenant=tenant).values_list("id", flat=True))

    @staticmethod
    def _far_ends(request, tenant, router, cables, dropped) -> dict:
        """Per cable, its ends away from the ``dropped`` devices (the B end
        when both sides hold one): ``[{"device_name", "port"}]``, or
        ``{"hidden": true}`` for a device the user may not view (#453)."""
        from auth_api import rbac

        from .models import Device

        user = request.user
        terms = {c.pk: router._terms.get(c.pk, []) for c in cables}
        devs = {d for ts in terms.values() for _e, d, _p in ts if d}
        names = dict(Device.objects.filter(pk__in=devs).values_list("id", "name"))
        viewable = None if user.is_superuser else rbac.ViewableRows(user, tenant)
        if viewable is not None:
            viewable.prime("device", devs)
        out = {}
        for c in cables:
            ts = terms[c.pk]
            near = {e for e, d, _p in ts if d in dropped}
            side = "A" if near == {"B"} else "B"
            ends = []
            for end, dev, port in ts:
                if end != side:
                    continue
                if dev is not None and viewable is not None and not viewable.may_view(
                    "device", dev
                ):
                    ends.append({"hidden": True, "device_name": None, "port": None})
                else:
                    ends.append({"hidden": False, "device_name": names.get(dev, ""),
                                 "port": port or ""})
            out[c.pk] = ends
        return out

    # ── Connect to… (new cables) ──

    def _connect_devices(self, request, tenant, router, objects, field) -> list:
        """The devices of ``objects`` (a device, or a rack's or cabinet's)
        placed on this plan, each one the user may view, as
        ``[(id, name)]`` in natural order. A hidden or unplaced device is
        never offered."""
        from auth_api import rbac

        from .models import Device

        if not isinstance(objects, list) or not objects:
            raise ValidationError({field: "Pick at least one object."})
        try:
            ids = self._dropped_devices(request, tenant, objects)
        except ValidationError as exc:
            raise ValidationError({field: exc.detail.get("objects", exc.detail)}) from None
        router.prime_devices(ids)
        viewable = None if request.user.is_superuser else rbac.ViewableRows(request.user, tenant)
        if viewable is not None:
            viewable.prime("device", ids)
        rows = Device.objects.filter(pk__in=ids, tenant=tenant).values_list("id", "name")
        out = [
            (pk, name) for pk, name in rows
            if router.tile_for(pk) is not None
            and (viewable is None or viewable.may_view("device", pk))
        ]
        return sorted(out, key=lambda r: (natural_key(r[1] or ""), str(r[0])))

    @staticmethod
    def _planned_statuses(tenant) -> list:
        """The tenant's statuses that mean planned work and apply to cables -
        what a new cable from Connect to… may take. Nothing is seeded: with
        none, the panel says so and links to Statuses."""
        from .models import Status

        return [
            {"id": str(s.pk), "name": s.name, "color": s.color}
            for s in Status.objects.filter(
                tenant=tenant, is_planned=True, available_to__contains=["cable"],
            ).order_by("weight", NATURAL_NAME)
        ]

    @staticmethod
    def _port_refs(raw, field) -> list[tuple[str, str]]:
        if raw in (None, ""):
            return []
        if not isinstance(raw, list) or len(raw) > 1024:
            raise ValidationError({field: "A list of {kind, id}."})
        out = []
        for item in raw:
            if not isinstance(item, dict) or not isinstance(item.get("kind"), str):
                raise ValidationError({field: "Each port is {kind, id}."})
            out.append((item["kind"], str(item.get("id"))))
        return out

    def _connect_preview(self, request, tenant, plan, crop, router, body, choices,
                         run_level):
        """``cable-plan`` with ``mode: new`` - Connect to…: new cables from
        ``source`` to ``targets`` (objects, as ``objects``), proposed or as
        the user edited them, routed like existing ones. Nothing is stored.

        Body: ``source``, ``targets``, ``family`` (``data``, ``console``,
        ``power``), ``per_target`` (cables to each target device, 1-8),
        ``include_mgmt``, ``exclude_ports`` (``[{kind, id}]`` the draft
        cables already take) and, once the user edits them, ``pairs``
        (``[{"key", "a": {kind, id}, "b": {kind, id}}]``), plus the routing
        keys of an ordinary preview (``choices`` by pair key,
        ``suggest_runs``, ``keep_runs``, ``run_level``).

        Answers ``pairs`` (``key``, ``a`` and ``b`` ports, ``type`` - a
        cable type that fits, ``route``/``via``/``suggestions``/``reason``
        as a cable row, ``error`` when a sent pair is not valid), ``short``
        (device pairs that got fewer cables than asked, and why),
        ``statuses`` (the planned cable statuses), ``can_add``,
        ``suggestions``, ``cell_mm`` and ``scale_source``."""
        import math
        from types import SimpleNamespace

        from auth_api import rbac

        from .cable_connect import (
            FAMILIES,
            PER_TARGET_MAX,
            cable_type_for,
            compatible,
            free_ports,
            interface_counts,
            kind_family,
            port_of,
            propose,
            read_port,
        )
        from .cable_routing import ROUTE_MAX, plan_batch, route_data

        family = body.get("family") or "data"
        if family not in FAMILIES:
            raise ValidationError({"family": "data, console or power."})
        per_target = body.get("per_target", 1)
        if not isinstance(per_target, int) or isinstance(per_target, bool) \
                or not 1 <= per_target <= PER_TARGET_MAX:
            raise ValidationError({"per_target": f"1 to {PER_TARGET_MAX}."})
        sources = self._connect_devices(request, tenant, router, body.get("source"), "source")
        targets = self._connect_devices(request, tenant, router, body.get("targets"), "targets")
        names = {str(pk): name for pk, name in [*sources, *targets]}
        uuids = {str(pk): pk for pk, _n in [*sources, *targets]}
        exclude = self._port_refs(body.get("exclude_ports"), "exclude_ports")
        include_mgmt = bool(body.get("include_mgmt"))
        free = free_ports(uuids.values(), family, include_mgmt=include_mgmt,
                          exclude=exclude, names=names)

        # Targets nearest the source first: route distance is what the
        # cables will run, the tile distance a fair stand-in.
        def at(dev):
            t = router.tile_for(dev)
            return (t.x + t.width / 2, t.y + t.height / 2)

        src0 = at(sources[0][0]) if sources else (0, 0)
        targets.sort(key=lambda r: (
            round(math.hypot(at(r[0])[0] - src0[0], at(r[0])[1] - src0[1]), 3),
            natural_key(r[1] or ""), str(r[0]),
        ))

        short_out: list = []
        errors: dict = {}
        raw_pairs = body.get("pairs")
        pairs: list = []
        if raw_pairs is None:
            device_pairs = [
                (str(s), str(t)) for s, _sn in sources for t, _tn in targets if s != t
            ]
            sizes = interface_counts(uuids.values())
            proposed, short = propose(
                device_pairs, free, per_target=per_target, sizes=sizes, limit=ROUTE_MAX,
            )
            pairs = [(f"pair-{i + 1}", a, b) for i, (a, b) in enumerate(proposed)]
            short_out = [
                {**s, "a_device": {"id": s["a_device"], "name": names.get(s["a_device"], "")},
                 "b_device": {"id": s["b_device"], "name": names.get(s["b_device"], "")}}
                for s in short
            ]
        else:
            if not isinstance(raw_pairs, list) or len(raw_pairs) > ROUTE_MAX:
                raise ValidationError({"pairs": f"A list of at most {ROUTE_MAX} pairs."})
            free_ids = {(p.kind, p.id) for ports in free.values() for p in ports}
            used: set = set()
            for i, item in enumerate(raw_pairs):
                if not isinstance(item, dict):
                    raise ValidationError({"pairs": "Each pair is {key, a, b}."})
                key = str(item.get("key") or f"pair-{i + 1}")[:64]
                ends = []
                problem = ""
                for side in ("a", "b"):
                    ref = item.get(side)
                    if not isinstance(ref, dict) or kind_family(ref.get("kind")) != family:
                        raise ValidationError({"pairs": f"Each side is a {family} port."})
                    obj = read_port(ref["kind"], ref.get("id"))
                    dev = str(obj.device_id) if obj is not None else None
                    if obj is None or dev not in names:
                        raise ValidationError({"pairs": [f"Unknown port {ref.get('id')}."]})
                    port = port_of(ref["kind"], obj, names[dev])
                    ends.append(port)
                    if (port.kind, port.id) not in free_ids:
                        problem = problem or f"{port.device_name} · {port.name} is not free."
                    elif (port.kind, port.id) in used:
                        problem = problem or f"{port.device_name} · {port.name} is in two cables."
                    used.add((port.kind, port.id))
                ok, why = compatible(*ends)
                if not ok:
                    problem = problem or why
                if problem:
                    errors[key] = problem
                pairs.append((key, ends[0], ends[1]))

        virtual = []
        for key, a, b in pairs:
            if key in errors:
                continue
            router.add_planned(key, [("A", uuids[a.device], a.name),
                                     ("B", uuids[b.device], b.name)])
            virtual.append(SimpleNamespace(pk=key))
        routes, suggestions = plan_batch(
            router, virtual, choices=choices, suggest=bool(body.get("suggest_runs")),
            keep_runs=body.get("keep_runs", True) is not False, level=run_level,
        )
        ox, oy = (crop.x, crop.y) if crop is not None else (0, 0)
        out = []
        for key, a, b in pairs:
            route = routes.get(key)
            row = {
                "key": key, "a": a.data(), "b": b.data(), "type": cable_type_for(a, b),
                "route": None, "via": None, "suggestions": [], "reason": "",
                "error": errors.get(key, ""),
            }
            if route is not None:
                row["route"] = route_data(route, dx=-ox, dy=-oy)
                row["via"] = route["via"]
                row["suggestions"] = route.get("suggestions", [])
            elif key not in errors:
                row["reason"] = "Both ends stand on one tile."
            out.append(row)
        drawing = getattr(plan, "drawing", None)
        return Response({
            "pairs": out,
            "short": short_out,
            "statuses": self._planned_statuses(tenant),
            "can_add": rbac.has_action(request.user, tenant, "cable", "add"),
            "suggestions": [
                {
                    **s,
                    "points": [[x - ox, y - oy] for x, y in s["points"]],
                    "run": [[x - ox, y - oy] for x, y in s["run"]] if s["run"] else None,
                }
                for s in suggestions
            ],
            "cell_mm": plan.cell_mm,
            "scale_source": drawing.scale_source if drawing is not None else None,
        })

    @action(detail=True, methods=["get"], url_path="cable-plan/ports")
    def cable_plan_ports(self, request, pk=None):
        """Free ports of one device for Connect to…'s port picker:
        ``?device=<id>&family=data&for=<kind>:<id>&include_mgmt=1&exclude=
        <kind>:<id>,…``. With ``for`` (the port at the other end), only the
        ports a direct cable may join to it. The device must be the
        tenant's and one the user may view. Answers ``{"ports": [...]}``."""
        from auth_api import rbac

        from .cable_connect import FAMILIES, compatible, free_ports, port_of, read_port
        from .models import Device

        self.get_object()
        tenant = self._tenant_or_403()
        q = request.query_params
        family = q.get("family") or "data"
        if family not in FAMILIES:
            raise ValidationError({"family": "data, console or power."})

        def visible_device(dev_id):
            try:
                d = Device.objects.filter(pk=dev_id, tenant=tenant).first()
            except (DjangoValidationError, ValueError, TypeError):
                return None
            if d is None or not (
                request.user.is_superuser
                or rbac.ViewableRows(request.user, tenant).may_view("device", d.pk)
            ):
                return None
            return d

        device = visible_device(q.get("device"))
        if device is None:
            raise ValidationError({"device": "Unknown device."})
        exclude = []
        for part in (q.get("exclude") or "").split(","):
            kind, _sep, pid = part.partition(":")
            if kind and pid:
                exclude.append((kind, pid))
        other = None
        if q.get("for"):
            kind, _sep, pid = q["for"].partition(":")
            obj = read_port(kind, pid)
            far = visible_device(obj.device_id) if obj is not None else None
            if far is None:
                raise ValidationError({"for": "Unknown port."})
            other = port_of(kind, obj, far.name)
        ports = free_ports([device.pk], family, include_mgmt=q.get("include_mgmt") == "1",
                           exclude=exclude, names={str(device.pk): device.name})
        rows = ports.get(str(device.pk), [])
        if other is not None:
            rows = [p for p in rows if compatible(p, other)[0]]
        return Response({"ports": [p.data() for p in rows]})

    @action(detail=True, methods=["get"], url_path="scene")
    @revision_scope.scoped
    def scene(self, request, pk=None):
        """Everything the 3D room view needs, in one fetch: the plan's physical
        dimensions, every tile (racks carrying their racked devices' geometry +
        face images), and the trays at their elevations. Static structure only -
        live status keeps coming from the sibling ``state`` action, so the 3D
        view polls exactly what the 2D canvas polls.

        Each kind is narrowed to the rows the reader may view, as ``contents/``
        narrows it, and a rack's devices to the ones they may view. A tile
        whose object they may not view keeps its box and reads ``hidden``,
        ``device_name`` Hidden, no rack or cabinet and no role colour (#453);
        a tray's ``cable_count`` counts the cables they may view and
        ``hidden_cable_count`` the others."""
        from django.utils import timezone

        from auth_api import rbac

        from . import floor_plan_snapshots as snaps
        from .cable_scope import viewable_cable_ids
        from .cable_routing import riser_links
        from .floor_plan_placement import HIDDEN, TileLinks
        from .floor_stacks import floor_elevation
        from .mounting import device_height_mm

        plan = self.get_object()
        src, crop = self._resolved(plan)
        tenant = _get_active_tenant(request)
        user = request.user

        def visible(qs, slug):
            return rbac.restrict_queryset(qs, user, tenant, slug, "view")

        tiles_qs = list(visible(src.tiles.select_related(
            "tile_type", "role_type", "rack__role", "cabinet__role", "device__role",
            "cabinet__cabinet_type", "device__device_type", "mount_tray",
        ).prefetch_related("cabinet__holes"), "floorplantile"))
        if crop is not None:
            tiles_qs = [t for t, _e in snaps.in_crop("tiles", tiles_qs, crop)]
        links = TileLinks(user, tenant)
        links.prime(tiles_qs)
        hidden_tiles = {t.pk for t in tiles_qs if links.hidden(t)}

        def linked_role_color(t):
            """A tile with no type of its own: its object's role colour."""
            if t.pk in hidden_tiles:
                return ""
            obj = t.device if t.device_id else t.rack if t.rack_id else \
                t.cabinet if t.cabinet_id else None
            role = getattr(obj, "role", None) if obj is not None else None
            return role.color if role is not None else ""

        def tile_icon(t):
            """The icon a tile draws with: a device's own or its type's, the
            tile's type, then its role; "" leaves the default to the client.
            A hidden object names nothing of its own."""
            obj = None if t.pk in hidden_tiles else (
                t.device if t.device_id else t.rack if t.rack_id else
                t.cabinet if t.cabinet_id else None
            )
            role = getattr(obj, "role", None) if obj is not None else None
            return (
                (obj.own_icon if t.device_id and obj is not None else "")
                or (t.tile_type.icon if t.tile_type_id else "")
                or (t.role_type.icon if t.role_type_id else "")
                or (getattr(role, "icon", "") or "")
            )

        shown = [t for t in tiles_qs if t.pk not in hidden_tiles]
        riser_reach = riser_links(src, [t for t in tiles_qs if t.riser]) \
            if crop is None else {}
        seen_plans = set(visible(
            FloorPlan.objects.filter(
                tenant=tenant,
                pk__in={p.floor_plan_id for ps in riser_reach.values() for p in ps},
            ), "floorplan",
        ).values_list("pk", flat=True)) if riser_reach else set()
        rack_ids = {t.rack_id for t in shown if t.rack_id}
        viewable_devices = visible(Device.objects.filter(tenant=tenant), "device")
        cabinet_counts = dict(
            viewable_devices.filter(cabinet_id__in={t.cabinet_id for t in shown if t.cabinet_id})
            .order_by().values("cabinet_id").annotate(n=Count("id"))
            .values_list("cabinet_id", "n")
        )
        # Racks, their devices and the feed each PDU hangs off: the geometry
        # a rack page's 3D view draws too (api.scene_geo).
        racks = scene_geo.load_racks(
            Rack.objects.filter(id__in=rack_ids), devices=viewable_devices
        )
        feed_types = scene_geo.power_feed_types(racks.values())
        img = scene_geo.image_url(request)
        # Racked devices draw their 3D models in their slots: their module
        # bays in one batch, and which types the reader may view.
        rack_types = scene_geo.prepare_rack_models(racks.values(), user, tenant)

        look_ctx = scene_geo.look_context(user, tenant)
        # The cable ways through the racks, of the cables the reader may view.
        ways = scene_geo.ways_geo(racks.values(), user, tenant)

        def rack_geo(r):
            return scene_geo.rack_geo(r, img, feed_types, rack_types, look_ctx, ways)

        def cabinet_geo(c):
            return scene_geo.cabinet_geo(c, cabinet_counts.get(c.id, 0))

        # Devices placed straight on the floor: a rack-unit box, or their
        # uploaded 3D model, where the reader may view them (#placed-3d).
        placed = scene_geo.load_placed_devices(
            viewable_devices.filter(
                id__in={t.device_id for t in shown if t.device_id},
                rack__isnull=True, cabinet__isnull=True,
            )
        )
        viewable_types = scene_geo.viewable_type_ids(user, tenant, placed.values())
        # What each one has in its module bays, for models that name bays:
        # one batch for the whole room (api.model_3d.installed_parts).
        from . import model_3d as _model_3d

        _model_3d.installed_parts(placed.values(), user, tenant)

        def placed_geo(t):
            d = placed.get(t.device_id) if t.device_id else None
            if d is None or t.pk in hidden_tiles:
                return None
            return scene_geo.placed_device_geo(d, img, viewable_types)

        tiles = [
            {
                "id": str(t.id),
                "x": t.x, "y": t.y,
                "w": t.width, "h": t.height,
                "orientation": t.orientation,
                "status": t.status,
                "label": t.label or "",
                "kind": "rack" if t.rack_id else
                        "cabinet" if t.cabinet_id else
                        "device" if t.device_id else "other",
                # The linked device's name - the 2D canvas labels device tiles
                # with it (tileName: label || linked.name) and the 3D room's
                # ghost boxes want the same fallback.
                "device_name": (
                    HIDDEN if t.device_id and t.pk in hidden_tiles
                    else t.device.name if t.device_id else ""
                ),
                "hidden": t.pk in hidden_tiles,
                # The type's name, so the 3D room can label unlinked tiles
                # ("build in advance": planned massing before objects exist).
                "type_name": (
                    t.tile_type.name if t.tile_type_id
                    else t.role_type.name if t.role_type_id else ""
                ),
                "color": (
                    (t.tile_type.color if t.tile_type_id else "")
                    or (t.role_type.color if t.role_type_id else "")
                    or t.color
                    or ("" if t.tile_type_id or t.role_type_id else linked_role_color(t))
                ),
                "icon": tile_icon(t),
                "is_zone": bool(t.tile_type_id and t.tile_type.is_zone),
                # A camera, by its type or role or by its device's role.
                "has_fov": bool(
                    (t.tile_type_id and t.tile_type.has_fov)
                    or (t.role_type_id and t.role_type.has_fov)
                    or (t.device_id and t.pk not in hidden_tiles
                        and t.device.role_id and t.device.role.has_fov)
                ),
                # Perforated zone types render as grate floor in 3D - the
                # cold-aisle supply-tile read.
                "perforated": bool(
                    t.tile_type_id and t.tile_type.perforated
                ),
                "rack": rack_geo(racks[t.rack_id])
                if t.rack_id and t.rack_id in racks else None,
                "cabinet": cabinet_geo(t.cabinet)
                if t.cabinet_id and t.pk not in hidden_tiles else None,
                "device": placed_geo(t),
                # How it hangs (api/mounting.py); the room works out the rest.
                "mount": t.mount,
                "mount_height_mm": t.mount_height_mm,
                "mount_drop_mm": t.mount_drop_mm,
                "mount_tray": str(t.mount_tray_id) if t.mount_tray_id else None,
                "mount_side": t.mount_side,
                "mount_tilt": t.mount_tilt,
                "aim_pan": t.aim_pan,
                "aim_tilt": t.aim_tilt,
                "aim_roll": t.aim_roll,
                # A view set by hand: the camera is turned to it.
                "fov_deg": t.fov_deg,
                "fov_distance": t.fov_distance,
                "fov_direction": t.fov_direction,
                "fov_ptz": t.fov_ptz,
                "height_above_floor_mm": device_height_mm(t, src),
                "riser": t.riser,
                # The risers it reaches on other floors the reader may view
                # (by hand, or at the same place on an aligned floor plan):
                # the 3D building draws a cable's climb between them.
                "riser_to": [
                    {"id": str(p.pk), "floor_plan": str(p.floor_plan_id)}
                    for p in riser_reach.get(t.pk, [])
                    if p.floor_plan_id in seen_plans
                ] if t.riser else [],
            }
            for t in tiles_qs
        ]
        tray_rows = [
            tr for tr in visible(src.trays.prefetch_related("cables"), "floorplantray")
            if crop is None or snaps.classify("trays", tr, crop)
        ]
        tray_cables = {tr.pk: {c.pk for c in tr.cables.all()} for tr in tray_rows}
        from .tray_lanes import room_data

        laned = room_data(src, tray_rows, user, tenant)
        seen_cables = viewable_cable_ids(
            user, tenant, set().union(*tray_cables.values())
        )
        trays = [
            {
                "id": str(tr.id),
                "name": tr.name,
                "kind": tr.kind,
                "color": tr.color,
                "level": tr.level,
                "elevation_mm": tr.elevation_mm,
                "points": tr.points,
                "width_mm": tr.width_mm,
                "side_height_mm": tr.side_height_mm,
                # Its lanes and the place of each cable (api/tray_lanes.py).
                "laid": laned.get(tr.pk),
                "cable_count": len(tray_cables[tr.pk] & seen_cables),
                "hidden_cable_count": len(tray_cables[tr.pk] - seen_cables),
            }
            for tr in tray_rows
        ]
        raised_floors = [
            {
                "id": str(a.id),
                "x": a.x, "y": a.y, "w": a.width, "h": a.height,
                "points": a.points or [],
                "plenum_mm": a.plenum_mm,
                "label": a.label, "color": a.color,
            }
            for a in visible(src.raised_floor_areas.all(), "floorplanraisedfloorarea")
            if crop is None or snaps.classify("raised_floors", a, crop)
        ]
        walls = [
            {
                "id": str(w.id),
                "label": w.label,
                "points": w.points,
                "height_mm": w.height_mm,
                # Its own, else what its material (its own or the plan's) gives.
                "thickness_mm": w.thickness_mm
                or getattr(w.material or src.wall_material, "thickness_mm", None),
                "material": building_material_ref(w.material or src.wall_material),
                "color": w.color,
                "openings": w.openings,
                "exterior": w.exterior,
            }
            for w in visible(src.walls.select_related("material"), "floorplanwall")
            if crop is None or snaps.classify("walls", w, crop)
        ]
        from .floor_plan_layers import map_in_3d

        background = img(plan.background_image) if plan.background_shown else None
        # The base map lies on the ground level only (and on a floor that
        # is no level), never on a basement's slab.
        base_map = img(plan.base_map.image) \
            if plan.base_map_id and map_in_3d(plan) else None
        if crop is not None:
            # In view cells; the 3D room draws no cut of the source's image.
            snaps.frame(plan)
            background = None
            base_map = None
            tiles = [snaps.shift("tiles", t, -crop.x, -crop.y) for t in tiles]
            raised_floors = [
                snaps.shift("raised_floors", a, -crop.x, -crop.y) for a in raised_floors
            ]
            trays = [snaps.shift("trays", t, -crop.x, -crop.y) for t in trays]
            walls = [snaps.shift("walls", w, -crop.x, -crop.y) for w in walls]
        return Response({
            "plan": {
                "id": str(plan.id),
                "name": plan.name,
                "grid_width": plan.grid_width,
                "grid_height": plan.grid_height,
                "cell_mm": plan.cell_mm,
                "ceiling_mm": plan.ceiling_mm,
                "ceiling_material": building_material_ref(src.ceiling_material),
                "ceiling_color": src.ceiling_color,
                "ceiling_thickness_mm": src.ceiling_thickness_mm,
                "background_image": background,
                "background_opacity": plan.background_opacity,
                "background_shown": plan.background_shown,
                "base_map": base_map,
                "map_opacity": plan.map_opacity,
                # "map" (street) or "sat": only the street map is muted.
                "basemap": (plan.base_map.basemap or "map") if base_map else None,
                # Building levels: where this floor sits in its aligned
                # floor plan (floor_stacks.floor_elevation), its slab and
                # its offset in the stack's frame.
                "elevation_mm": floor_elevation(plan),
                "slab_mm": plan.slab_mm,
                "align_dx": plan.align_dx,
                "align_dy": plan.align_dy,
                "align_rot": plan.align_rot,
            },
            "tiles": tiles,
            # The racks' horizontal cable managers' parts, each once.
            "managers": scene_geo.managers_geo(racks.values(), look_ctx),
            "trays": trays,
            "raised_floors": raised_floors,
            "walls": walls,
            "as_of": timezone.now().isoformat(),
        })

    @action(detail=True, methods=["get"], url_path="cable-paths")
    def cable_paths(self, request, pk=None):
        """Resolve each cable on this plan to its two endpoint tiles - a
        device-linked tile, else the device's rack or cabinet tile - so the canvas can
        draw the physical A↔B run. Includes cables routed through a tray here,
        AND any cable whose ends are both placed on the plan (drawn straight
        when it has no tray).

        Only the cables the reader may view are listed - the scope of
        ``/api/cables/`` (tenant, cable grants and their sites);
        ``hidden_count`` counts the others. An end on a device the reader may
        not view keeps its tile but reads ``{"device": null, "port": null,
        "hidden": true}`` (#453). Only tiles the reader may view are named.
        ``a_far`` / ``b_far`` list the ends on no tile here: the device and
        port (or only ``hidden``), ``floor_plan`` - the floor of this plan's
        stack it is placed on, if any - and ``place``, the device, rack or
        cabinet to place to bring it here when it is on this plan's site.
        The query count does not grow with the cables."""
        from .cable_types import min_bend, outer_diameter
        from django.db.models import Prefetch

        from auth_api import rbac

        from . import floor_plan_snapshots as snaps
        from .cable_scope import viewable_cable_ids
        from .models import Cable, CableTermination, Device, Rack
        from .pathfinding import RACK_PLINTH_MM, U_PITCH_MM

        plan = self.get_object()
        plan, crop = self._resolved(plan)
        tenant = _get_active_tenant(request)
        user = request.user
        # tile lookups: device / rack / cabinet → tile (first placed wins),
        # over the tiles the reader may view, as contents/ lists them.
        device_tile: dict = {}
        rack_tile: dict = {}
        cabinet_tile: dict = {}
        tiles = rbac.restrict_queryset(
            plan.tiles.order_by("y", "x", "id"), user, tenant, "floorplantile", "view"
        )
        shown_trays = None
        if crop is not None:
            tiles = [t for t, _e in snaps.in_crop("tiles", tiles, crop)]
            shown_trays = {
                tr.pk for tr, _e in snaps.in_crop("trays", plan.trays.all(), crop)
            }
        for t in tiles:
            if t.device_id:
                device_tile.setdefault(t.device_id, str(t.id))
            if t.rack_id:
                rack_tile.setdefault(t.rack_id, str(t.id))
            if t.cabinet_id:
                cabinet_tile.setdefault(t.cabinet_id, str(t.id))

        # Devices reachable on this plan: directly tiled, or in a tiled rack
        # or cabinet.
        placed_device_ids = set(device_tile)
        if rack_tile or cabinet_tile:
            placed_device_ids.update(
                Device.objects.filter(
                    Q(rack_id__in=rack_tile) | Q(cabinet_id__in=cabinet_tile)
                ).values_list("id", flat=True)
            )
        # Cables to show: routed through a tray here, OR touching a placed
        # device (so a device↔device run shows even with no tray).
        touches_placed = Q()
        for field in CableTermination.POINT_FIELDS:
            if field in ("power_feed", "circuit_termination"):
                continue  # neither hangs off a device
            touches_placed |= Q(**{f"terminations__{field}__device_id__in": placed_device_ids})
        candidates = set(
            Cable.objects.filter(tenant=tenant)
            .filter(
                Q(trays__floor_plan=plan) | Q(floor_plan_paths__floor_plan=plan)
                | touches_placed
            )
            .values_list("id", flat=True)
        )
        visible = viewable_cable_ids(user, tenant, candidates)
        # Each end's port comes in the termination's own query: term.point
        # over a bare prefetch read one query per termination.
        cables = list(
            Cable.objects.filter(pk__in=visible)
            .select_related("status", "cable_type")
            .order_by("created_at", "pk")
            .prefetch_related(
                Prefetch(
                    "terminations",
                    queryset=CableTermination.objects.select_related(
                        *CableTermination.POINT_FIELDS
                    ),
                ),
                "trays",
            )
        )
        # Devices we may need a rack for (those not directly tiled).
        wanted_devices = set()
        term_cache = {}
        for cable in cables:
            terms = []
            for term in cable.terminations.all():
                point = term.point
                dev_id = getattr(point, "device_id", None)
                if dev_id is not None:
                    wanted_devices.add(dev_id)
                # Port name rides along so the 3D room can anchor the run to
                # the exact photo-port quad on the device face.
                terms.append((term.end, dev_id, getattr(point, "name", "")))
            term_cache[cable.id] = terms
        device_home = {}
        device_name = {}
        device_site = {}
        for d, rack_id, cabinet_id, name, site_id in Device.objects.filter(
            id__in=wanted_devices
        ).values_list("id", "rack_id", "cabinet_id", "name", "site_id"):
            device_home[d] = (rack_id, cabinet_id)
            device_name[d] = name or ""
            device_site[d] = site_id
        # A rack tile's top (mm above the floor): the drop term of the
        # route length the canvas works out (pathfinding.rack_drop_mm).
        tile_top_mm = {
            rack_tile[r]: round(u * U_PITCH_MM + RACK_PLINTH_MM)
            for r, u in Rack.objects.filter(id__in=rack_tile).values_list(
                "id", "u_height"
            )
            if u is not None
        }
        # An end on a device the reader may not view is named Hidden.
        viewable = None if user.is_superuser else rbac.ViewableRows(user, tenant)
        if viewable is not None:
            viewable.prime("device", wanted_devices)

        def tile_for(dev_id):
            if dev_id is None:
                return None
            if dev_id in device_tile:
                return device_tile[dev_id]
            rack_id, cabinet_id = device_home.get(dev_id, (None, None))
            if rack_id and rack_id in rack_tile:
                return rack_tile[rack_id]
            return cabinet_tile.get(cabinet_id) if cabinet_id else None

        def point_for(dev_id, port):
            if viewable is not None and not viewable.may_view("device", dev_id):
                return {"device": None, "port": None, "hidden": True}
            return {"device": str(dev_id), "port": port,
                    "device_name": device_name.get(dev_id, "")}

        # An end off this plan (a_far / b_far): its device and port, the
        # floor of this plan's stack it stands on, and what to place to
        # bring it here when it is on this plan's site. A Hidden end (#453)
        # reads nothing more.
        far_devs = {
            dev_id
            for terms in term_cache.values()
            for _end, dev_id, _port in terms
            if dev_id is not None and tile_for(dev_id) is None
            and (viewable is None or viewable.may_view("device", dev_id))
        }
        far_floor: dict = {}
        if far_devs and plan.stack_id:
            homes = [device_home.get(d, (None, None)) for d in far_devs]
            floors = rbac.restrict_queryset(
                FloorPlan.objects.filter(tenant=tenant, stack_id=plan.stack_id)
                .exclude(pk=plan.pk),
                user, tenant, "floorplan", "view",
            )
            by_link: dict = {}
            for dev, rack, cab, fp_id, fp_name in (
                FloorPlanTile.objects.filter(floor_plan__in=floors)
                .filter(
                    Q(device_id__in=far_devs)
                    | Q(rack_id__in={r for r, _c in homes if r})
                    | Q(cabinet_id__in={c for _r, c in homes if c})
                )
                .order_by("floor_plan__floor_order", "floor_plan__name", "id")
                .values_list("device_id", "rack_id", "cabinet_id",
                             "floor_plan_id", "floor_plan__name")
            ):
                ref = {"id": str(fp_id), "name": fp_name}
                for key in (("d", dev), ("r", rack), ("c", cab)):
                    if key[1]:
                        by_link.setdefault(key, ref)
            for d in far_devs:
                rack_id, cabinet_id = device_home.get(d, (None, None))
                far_floor[d] = (
                    by_link.get(("d", d)) or by_link.get(("r", rack_id))
                    or by_link.get(("c", cabinet_id))
                )
        plan_site = plan.site_id or (plan.location.site_id if plan.location_id else None)

        def far_for(dev_id, port):
            point = point_for(dev_id, port)
            if point.get("hidden"):
                return point
            rack_id, cabinet_id = device_home.get(dev_id, (None, None))
            place = None
            if plan_site is not None and device_site.get(dev_id) == plan_site:
                place = (
                    {"kind": "rack", "id": str(rack_id)} if rack_id
                    else {"kind": "cabinet", "id": str(cabinet_id)} if cabinet_id
                    else {"kind": "device", "id": str(dev_id)}
                )
            return {**point, "floor_plan": far_floor.get(dev_id), "place": place}

        # Stored routes (the documented paths), the ones the reader may view,
        # with whether each is out of date against the plan as it is now.
        from .cable_routing import PlanRouter, path_data
        from .models import FloorPlanCablePath

        stored = {
            p.cable_id: p
            for p in rbac.restrict_queryset(
                FloorPlanCablePath.objects.filter(
                    floor_plan=plan, cable_id__in=[c.id for c in cables]
                ),
                user, tenant, "floorplancablepath", "view",
            )
        }
        stored_data = {}
        if stored:
            router = PlanRouter(plan)
            router.prime_paths(stored.values())
            dx, dy = (-crop.x, -crop.y) if crop is not None else (0, 0)
            for cid, p in stored.items():
                stored_data[cid] = path_data(p, stale=router.stale(p), dx=dx, dy=dy)

        result = []
        for cable in cables:
            a_tiles, b_tiles = [], []
            a_points, b_points = [], []
            a_far, b_far = [], []
            for end, dev_id, port in term_cache[cable.id]:
                tile_id = tile_for(dev_id)
                if tile_id is None:
                    if dev_id is not None:
                        (a_far if end == "A" else b_far).append(far_for(dev_id, port))
                    continue
                (a_tiles if end == "A" else b_tiles).append(tile_id)
                (a_points if end == "A" else b_points).append(point_for(dev_id, port))
            a_tiles = list(dict.fromkeys(a_tiles))
            b_tiles = list(dict.fromkeys(b_tiles))
            st = cable.status
            result.append(
                {
                    "id": str(cable.id),
                    "label": str(cable),
                    "color": cable.color,
                    "type": cable.type,
                    "type_display": cable.get_type_display() if cable.type else "",
                    "outer_diameter_mm": outer_diameter(cable),
                    "min_bend_mm": min_bend(cable),
                    "status": {
                        "id": str(st.id),
                        "name": st.name,
                        "color": st.color,
                        "text_color": st.text_color,
                        "is_planned": st.is_planned,
                    } if st is not None else None,
                    "length": float(cable.length) if cable.length is not None else None,
                    "length_unit": cable.length_unit or "m",
                    "length_source": cable.length_source,
                    "path": stored_data.get(cable.id),
                    "a_top_mm": tile_top_mm.get(a_tiles[0], 0) if a_tiles else 0,
                    "b_top_mm": tile_top_mm.get(b_tiles[0], 0) if b_tiles else 0,
                    "a_tiles": a_tiles,
                    "b_tiles": b_tiles,
                    "a_points": a_points,
                    "b_points": b_points,
                    "a_far": a_far,
                    "b_far": b_far,
                    "tray_ids": [
                        str(tr.id)
                        for tr in cable.trays.all()
                        if tr.floor_plan_id == plan.id
                        and (shown_trays is None or tr.id in shown_trays)
                    ],
                }
            )
        return Response({"cables": result, "hidden_count": len(candidates - visible)})

    @action(detail=True, methods=["get"], url_path=r"cable-panel/(?P<cable_id>[0-9a-f-]{36})")
    def cable_panel(self, request, pk=None, cable_id=None):
        """The cable panel (``api.floor_plan_panels``): a cable the reader may
        view, with each end's device and port in full. An end on a device
        the reader may not view reads only ``{"hidden": true}`` (#453); a
        cable they may not view is a 404."""
        from . import floor_plan_panels
        from .cable_scope import viewable_cable_ids
        from .models import Cable

        plan = self.get_object()
        self._resolved(plan)
        tenant = _get_active_tenant(request)
        cable = Cable.objects.filter(tenant=tenant, pk=cable_id).select_related(
            "status"
        ).first()
        if cable is None or not viewable_cable_ids(request.user, tenant, {cable.pk}):
            raise NotFound("No such cable.")
        return Response(floor_plan_panels.cable_panel(request, tenant, cable))

    @action(detail=True, methods=["get"], url_path=r"tile-panel/(?P<tile_id>[0-9a-f-]{36})")
    def tile_panel(self, request, pk=None, tile_id=None):
        """A device or rack tile's panel (``api.floor_plan_panels``): the
        object's facts, monitoring, a device's port summary or a rack's
        devices. A tile whose object the reader may not view reads only
        ``{"kind": …, "hidden": true}``; another tile kind is a 400."""
        from auth_api import rbac

        from . import floor_plan_panels
        from . import floor_plan_snapshots as snaps
        from .floor_plan_placement import TileLinks, tile_link

        plan = self.get_object()
        src, crop = self._resolved(plan)
        tenant = _get_active_tenant(request)
        tile = rbac.restrict_queryset(
            src.tiles.filter(pk=tile_id).select_related("device", "rack", "cabinet"),
            request.user, tenant, "floorplantile", "view",
        ).first()
        if tile is None or (crop is not None and not snaps.in_crop("tiles", [tile], crop)):
            raise NotFound("No such tile on this plan.")
        kind, _pk = tile_link(tile)
        if kind not in ("device", "rack", "cabinet"):
            raise ValidationError(
                {"detail": "Only device, rack and cabinet tiles have a panel."}
            )
        links = TileLinks(request.user, tenant)
        if links.hidden(tile):
            return Response({"kind": kind, "hidden": True})
        if kind == "device":
            return Response(floor_plan_panels.device_panel(request, tenant, tile.device))
        # ?device=<id>: one of the rack's or cabinet's devices (a device
        # clicked in the 3D room), when the reader may view it.
        from .topology_views import _uuid_param

        device_id = _uuid_param(request.query_params, "device")
        if device_id:
            home = {"rack_id": tile.rack_id} if kind == "rack" else {
                "cabinet_id": tile.cabinet_id
            }
            device = rbac.restrict_queryset(
                Device.objects.filter(tenant=tenant, pk=device_id, **home),
                request.user, tenant, "device", "view",
            ).first()
            if device is None:
                return Response({"kind": "device", "hidden": True})
            return Response(floor_plan_panels.device_panel(request, tenant, device))
        if kind == "cabinet":
            return Response(floor_plan_panels.cabinet_panel(request, tenant, tile.cabinet))
        return Response(floor_plan_panels.rack_panel(request, tenant, tile.rack))

    @action(detail=True, methods=["get"], url_path="callouts")
    def callouts(self, request, pk=None):
        """What each device, rack or cabinet tile's callout on the 2D plan
        adds under its name (``api.floor_plan_panels.plan_callouts``):
        ``{"tiles": {tile id: [{key, label, value, color?}]}}`` - the
        callout fields of the panel layout its object takes, only for
        tiles the reader may view whose object they may view."""
        from auth_api import rbac

        from . import floor_plan_panels
        from . import floor_plan_snapshots as snaps

        plan = self.get_object()
        src, crop = self._resolved(plan)
        tenant = _get_active_tenant(request)
        tiles = list(
            rbac.restrict_queryset(
                src.tiles.filter(
                    Q(device__isnull=False) | Q(rack__isnull=False) | Q(cabinet__isnull=False)
                ),
                request.user, tenant, "floorplantile", "view",
            )
        )
        if crop is not None:
            tiles = [t for t, _edge in snaps.in_crop("tiles", tiles, crop)]
        return Response({"tiles": floor_plan_panels.plan_callouts(request, tenant, tiles)})

    @action(detail=True, methods=["get"], url_path="cable-schedule")
    def cable_schedule(self, request, pk=None):
        """The plan's cable schedule (``api/cable_schedule.py``): every cable
        with a stored route here or an end on a device placed here, with its
        ends, route, lengths and notes, grouped by room or by tray
        (``?group=room|tray``), with totals per cable type. Cables the
        reader may not view are counted in ``hidden_count``."""
        from . import cable_schedule

        view = self.get_object()
        plan, crop = self._resolved(view)
        tenant = self._tenant_or_403()
        return Response(cable_schedule.build(
            plan, crop, request.user, tenant, group=request.query_params.get("group", "room"),
        ))

    @action(detail=True, methods=["get"], url_path="cable-schedule/closeups")
    def cable_schedule_closeups(self, request, pk=None):
        """The close-up pages the schedule PDF will have for an overview
        framed to ``?box=x,y,w,h`` (plan px) on ``?size=`` / ``?orientation=``
        paper (``?closeups=auto|on|off``): each page's label, plan box and
        scale, for the page to draw the plan at before it posts the PDF."""
        from . import cable_schedule

        view = self.get_object()
        plan, crop = self._resolved(view)
        return cable_schedule.closeup_layout(request, view, plan, crop, self._tenant_or_403())

    @action(detail=True, methods=["post"], url_path="cable-schedule/pdf")
    def cable_schedule_pdf(self, request, pk=None):
        """The cable schedule on paper (WeasyPrint; A4 landscape unless
        ``paper`` says), grouped as ``group`` says, optionally with the
        posted plan drawing (``svg``) on the first page. ``?print=1``
        answers with a short-lived link, as the floor-plan PDF does."""
        from . import cable_schedule

        view = self.get_object()
        plan, crop = self._resolved(view)
        return cable_schedule.export_pdf(request, view, plan, crop, self._tenant_or_403())

    @action(detail=True, methods=["get"],
            url_path=r"cable-schedule/pdf/(?P<token>[A-Za-z0-9_-]+)")
    def cable_schedule_pdf_file(self, request, pk=None, token=None):
        """The schedule PDF a ``cable-schedule/pdf/?print=1`` kept."""
        from . import cable_schedule

        return cable_schedule.export_pdf_file(request, self.get_object(), token)

    @action(detail=True, methods=["get"], url_path="risers")
    def risers(self, request, pk=None):
        """The riser tiles a riser of this plan may pair with: those on the
        other floors of its site the reader may view, each with its floor and
        the riser it pairs with now (``pair``, null when free)."""
        from auth_api import rbac

        view = self.get_object()
        plan, _crop = self._resolved(view)
        tenant = self._tenant_or_403()
        plans = rbac.restrict_queryset(
            FloorPlan.objects.filter(tenant=tenant, site_id=plan.site_id, kind="plan")
            .exclude(pk=plan.pk),
            request.user, tenant, "floorplan", "view",
        )
        tiles = rbac.restrict_queryset(
            FloorPlanTile.objects.filter(floor_plan__in=plans, riser=True)
            .select_related("floor_plan__stack"),
            request.user, tenant, "floorplantile", "view",
        ).order_by("floor_plan__stack__name", "floor_plan__floor_order",
                   "floor_plan__name", "label", "y", "x")
        tiles = list(tiles)
        back = dict(
            FloorPlanTile.objects.filter(riser_to__in=tiles, riser=True)
            .values_list("riser_to_id", "pk")
        )
        return Response({"risers": [
            {
                "id": str(t.pk),
                "label": t.label or "Riser",
                "floor_plan": {
                    "id": str(t.floor_plan_id), "name": t.floor_plan.name,
                    "stack": t.floor_plan.stack.name if t.floor_plan.stack_id else "",
                },
                "pair": (
                    str(t.riser_to_id) if t.riser_to_id
                    else str(back[t.pk]) if t.pk in back else None
                ),
            }
            for t in tiles
        ]})

    @action(detail=True, methods=["post"], url_path="background",
            parser_classes=[MultiPartParser, FormParser])
    def background(self, request, pk=None):
        """Upload / clear the blueprint image (multipart). Send a
        `background_image` file to set, or `clear=1` to remove."""
        plan = self.get_object()
        self._not_on_view(plan, "The background")
        if request.data.get("map_refresh"):
            # Refresh map: the browser's render of the plan's box from the
            # current tiles (api/floor_plan_geo.py).
            from .floor_plan_geo import refresh_background

            plan = refresh_background(request, plan)
            return Response(FloorPlanSerializer(plan, context={"request": request}).data)
        # The floor's own picture: the layer over the base map, which stays
        # (``map/``).
        if "background_image" in request.FILES:
            plan.background_image = request.FILES["background_image"]
        if request.data.get("clear"):
            plan.background_image = None
        plan.save()
        return Response(FloorPlanSerializer(plan, context={"request": request}).data)

    @extend_schema(summary="Set, update or remove a floor's base map (a Site map snapshot)")
    @action(detail=True, methods=["post", "delete"], url_path="map",
            parser_classes=[MultiPartParser, FormParser])
    def base_map(self, request, pk=None):
        """``POST``: ``image`` (the browser's render of the box), ``basemap``
        (``map``/``sat``), ``zoom``, and ``bbox`` on a plan with no geo
        anchor yet - the box must be the grid's real size. On an anchored
        plan the box is the anchor's and the render replaces the map
        (Update snapshot). With ``grid`` [w, h] and ``offset`` [x, y] the
        frame is free - larger, smaller or elsewhere: the grid takes its
        size, everything moves by ``offset`` and the plan is anchored to it,
        on every level that goes with it (``grow_and_map``). ``DELETE`` removes the map - and the geo anchor -
        from every floor it lies under (api/floor_plan_layers.py)."""
        from audit.context import cause

        from .floor_plan_from_map import _clean_bbox
        from .floor_plan_geo import has_anchor, refresh_background, set_anchor
        from .floor_plan_layers import check_frame, remove_map

        plan = self.get_object()
        self._not_on_view(plan, "The map")
        if request.method == "DELETE":
            with transaction.atomic(), cause("Map removed"):
                plan = FloorPlan.objects.select_for_update().get(pk=plan.pk)
                remove_map(plan)
            return Response(status=drf_status.HTTP_204_NO_CONTENT)
        if "image" not in request.FILES:
            raise ValidationError({"image": ["The rendered map."]})
        if request.data.get("grid") not in (None, ""):
            # A new frame: resize and re-anchor the grid (and the levels
            # that go with it) and map the frame (api/floor_plan_geo.py).
            from .floor_plan_geo import grow_and_map

            return grow_and_map(self, request, plan)
        if not has_anchor(plan):
            raw = request.data.get("bbox")
            if raw in (None, ""):
                raise ValidationError({"bbox": ["Frame the plan on the map."]})
            bbox = _clean_bbox(raw)
            check_frame(plan, bbox)
            with transaction.atomic():
                locked = FloorPlan.objects.select_for_update().get(pk=plan.pk)
                set_anchor(locked, list(bbox))
                locked.save()
                plan = refresh_background(request, locked, "image")
        else:
            plan = refresh_background(request, plan, "image")
        plan = FloorPlan.objects.select_related(
            "site", "location", "stack", "base_map").get(pk=plan.pk)
        return Response(FloorPlanSerializer(plan, context={"request": request}).data)

    @extend_schema(summary="Grow a plan made from the Site map to a larger box")
    @action(detail=True, methods=["post"], url_path="expand",
            parser_classes=[MultiPartParser, FormParser, ObjectJSONParser])
    def expand(self, request, pk=None):
        """``{"bbox": [s, w, n, e], "version"?}`` and optionally the
        browser's render of the new box as ``background_image``: the grid
        grows in whole cells and everything on the plan moves by the cells
        added west and north, in one transaction (api/floor_plan_geo.py)."""
        from .floor_plan_geo import expand

        return expand(self, request, self.get_object())

    @action(detail=True, methods=["post"], url_path="import-outlines")
    def import_outlines(self, request, pk=None):
        """The Site map outlines inside the plan's box that no area on it
        stands for: ``dry_run`` lists them, ``apply`` adds the ticked ones as
        areas (api/floor_plan_geo.py)."""
        from .floor_plan_geo import import_outlines

        return import_outlines(self, request, self.get_object())

    @action(detail=True, methods=["post"], url_path="tiles/bulk")
    def tiles_bulk(self, request, pk=None):
        """Apply many tile edits in one transaction - the editor mutates many
        tiles at once (drag several, paint a wall run). Payload
        ``{create: [...], update: [{id, ...}], delete: [ids]}`` → the fresh
        tile list. Deletes run first so a move-recreate can't collide."""
        plan = self.get_object()
        if plan.kind == "view":
            raise ValidationError({"detail": "A view saves through bulk/."})
        creates = request.data.get("create") or []
        updates = request.data.get("update") or []
        deletes = request.data.get("delete") or []
        if not isinstance(creates, list) or not isinstance(updates, list) \
                or not isinstance(deletes, list):
            raise ValidationError({"detail": "create/update/delete must be lists."})

        def _tile_or_none(tile_pk):
            from django.core.exceptions import ValidationError as DjangoValidationError
            try:
                return plan.tiles.filter(pk=tile_pk).first()
            except (DjangoValidationError, ValueError):  # malformed UUID → 400/skip
                return None

        with transaction.atomic():
            for pk_ in deletes:
                tile = _tile_or_none(pk_)
                if tile is not None:
                    tile.delete()
            for item in updates:
                if not isinstance(item, dict) or not item.get("id"):
                    raise ValidationError({"update": "Each update needs an id."})
                tile = _tile_or_none(item["id"])
                if tile is None:
                    raise ValidationError({"update": f"Unknown tile {item['id']}."})
                ser = FloorPlanTileSerializer(
                    tile, data=item, partial=True,
                    context={"request": request, "floor_plan": plan},
                )
                ser.is_valid(raise_exception=True)
                ser.save()
            for item in creates:
                ser = FloorPlanTileSerializer(
                    data=item, context={"request": request, "floor_plan": plan}
                )
                ser.is_valid(raise_exception=True)
                ser.save(floor_plan=plan)
        tiles = _plan_tiles(plan)
        return Response(
            FloorPlanTileSerializer(tiles, many=True, context={"request": request}).data
        )

    #: Operations one ``bulk/`` save may carry.
    BULK_MAX = 5000

    @action(detail=True, methods=["post"], url_path="bulk")
    def bulk(self, request, pk=None):
        """The editor's Save: tiles, areas, labels, walls, raised floors and
        trays in one transaction. ``{"tiles": {create, update, delete},
        "areas": {...}, "labels": {...}, "walls": {...}, "raised_floors":
        {...}, "trays": {...}}`` (each key optional; an update carries its
        ``id``) -> the plan's fresh ``{"tiles", "areas", "labels", "walls",
        "raised_floors", "tray_rows"}`` in the contents shape. Deletes run
        first. At most ``BULK_MAX`` operations. A wall, raised floor or tray
        needs its own row permission, as on its endpoint. New trays go in
        ``trays.create`` with their draft key (:meth:`_bulk_trays_spec`),
        which a tile may name as its ``mount_tray_id``; a tray writes its
        cables only when it carries ``cable_ids``.
        ``cable_paths`` (:meth:`_cable_paths_spec`) stores routes last.

        An update - or a delete sent as ``{"id", "version"}`` - may carry the
        ``version`` (the row's ``updated_at``) it was based on. When a row
        changed since, nothing is written and the answer is a 409 listing
        each changed row as it is now (``current`` null when it was deleted).
        Rows sent without a version are written as before (last one wins).

        Through a live view, rows are in the view's cells and are the
        source's: updates and deletes take only rows wholly inside the
        view, every row written must stay inside it, the source must be one
        the user may change, and the answer is the view's rows."""
        import contextlib

        from django.core.exceptions import ValidationError as DjangoValidationError

        from audit.context import cause

        from . import floor_plan_snapshots as snaps

        view = self.get_object()
        self._orphan(view)
        plan, crop = self._resolved(view, "change")
        kinds = (
            ("tiles", plan.tiles, FloorPlanTileSerializer, "tile"),
            ("areas", plan.areas, FloorPlanAreaSerializer, "area"),
            ("labels", plan.labels, FloorPlanLabelSerializer, "label"),
            ("walls", plan.walls, FloorPlanWallSerializer, "wall"),
            ("raised_floors", plan.raised_floor_areas,
             FloorPlanRaisedFloorAreaSerializer, "raised_floor"),
            ("trays", plan.trays, FloorPlanTraySerializer, "tray"),
        )
        specs = {}
        total = 0
        for key, _rel, _ser, _noun in kinds:
            spec = request.data.get(key) or {}
            if not isinstance(spec, dict):
                raise ValidationError({key: "An object of create/update/delete lists."})
            parts = {}
            for op in ("create", "update", "delete"):
                # New trays carry their draft key (``_bulk_trays_spec``).
                rows = [] if key == "trays" and op == "create" else spec.get(op) or []
                if not isinstance(rows, list):
                    raise ValidationError({key: f"{op} must be a list."})
                parts[op] = rows
                total += len(rows)
            specs[key] = parts
        paths_spec = self._cable_paths_spec(request.data.get("cable_paths"))
        total += len(paths_spec["upsert"]) + len(paths_spec["delete"])
        trays_spec = self._bulk_trays_spec(request.data.get("trays"))
        total += len(trays_spec)
        cables_spec = self._bulk_cables_spec(request.data.get("cables"))
        total += len(cables_spec)
        # Routes of the cables this save makes name them by their key: they
        # are written after them, with no version to check.
        new_keys = {c["key"] for c in cables_spec}
        new_paths = [p for p in paths_spec["upsert"] if str(p["cable"]) in new_keys]
        paths_spec["upsert"] = [
            p for p in paths_spec["upsert"] if str(p["cable"]) not in new_keys
        ]
        if total > self.BULK_MAX:
            raise ValidationError(
                {"detail": f"At most {self.BULK_MAX} changes in one save."}
            )
        if crop is not None:
            for key, parts in specs.items():
                parts["create"] = [snaps.shift(key, r, crop.x, crop.y) for r in parts["create"]]
                parts["update"] = [snaps.shift(key, r, crop.x, crop.y) for r in parts["update"]]

        def row(rel, row_pk):
            try:
                return rel.filter(pk=row_pk).first()
            except (DjangoValidationError, ValueError, TypeError):
                return None

        ctx = {"request": request, "floor_plan": plan}
        written = []
        # A new area's draft key -> its id: a wall saved with it may name
        # the key as its ``source_area_id``.
        area_keys: dict[str, str] = {}

        # A new tray's key -> its id: a tile saved with it may name the key
        # as its ``mount_tray_id``.
        tray_keys: dict[str, str] = {}

        def linked(body):
            ref = body.get("mount_tray_id")
            if isinstance(ref, str) and ref in tray_keys:
                body = {**body, "mount_tray_id": tray_keys[ref]}
            ref = body.get("source_area_id")
            if isinstance(ref, str) and ref in area_keys:
                body = {**body, "source_area_id": area_keys[ref]}
            return body

        may = self._bulk_row_permission(request, self._tenant_or_403())
        via = cause(f"Through the view {view.name}"[:255]) if crop is not None \
            else contextlib.nullcontext()
        paths_out: list = []
        with transaction.atomic(), via:
            conflicts = self._bulk_conflicts(request, plan, kinds, specs)
            conflicts += self._cable_path_conflicts(request, plan, crop, paths_spec)
            if conflicts:
                if crop is not None:
                    keys = {noun: key for key, _rel, _ser, noun in kinds}
                    for c in conflicts:
                        if c.get("current") and c["kind"] in keys:
                            c["current"] = snaps.shift(
                                keys[c["kind"]], c["current"], -crop.x, -crop.y
                            )
                return Response(
                    {"detail": "Changed elsewhere since you opened the plan.",
                     "conflicts": conflicts},
                    status=drf_status.HTTP_409_CONFLICT,
                )
            if crop is not None:
                self._view_rows_editable(view, plan, crop, kinds, specs, row)

            def drop(key, rel):
                for pk_ in specs[key]["delete"]:
                    if isinstance(pk_, dict):
                        pk_ = pk_.get("id")
                    obj = row(rel, pk_)
                    if obj is not None:
                        may(key, "delete", obj)
                        obj.delete()

            # A tray goes after the tiles are written: the ones the save
            # takes off it are off it by then, and the rest are hung under
            # the ceiling (api/mounting.py).
            for key, rel, _ser, _noun in kinds:
                if key != "trays":
                    drop(key, rel)
            # New trays (runs kept from "After placing") first: a tile may
            # hang on one.
            tray_keys.update(self._bulk_trays(request, plan, crop, trays_spec))
            ctx["placed_tiles"] = {
                str(t.get("id")) for t in specs["tiles"]["update"] if isinstance(t, dict)
            }
            for key, rel, ser_cls, noun in kinds:
                if key == "trays":
                    drop(key, rel)
                for item in specs[key]["update"]:
                    if not isinstance(item, dict) or not item.get("id"):
                        raise ValidationError({key: "Each update needs an id."})
                    obj = row(rel, item["id"])
                    if obj is None:
                        raise ValidationError({key: f"Unknown {noun} {item['id']}."})
                    body = {k: v for k, v in _on_plan(item).items() if k != "version"}
                    if key in ("walls", "tiles"):
                        body = linked(body)
                    may(key, "change", obj)
                    ser = ser_cls(obj, data=body, partial=True, context=ctx)
                    ser.is_valid(raise_exception=True)
                    saved = ser.save()
                    may(key, "change", saved)
                    written.append((key, saved))
                for item in specs[key]["create"]:
                    if not isinstance(item, dict):
                        raise ValidationError({key: "Each create is an object."})
                    body = _on_plan(item)
                    draft_key = body.pop("key", None) if key == "areas" else None
                    if key in ("walls", "tiles"):
                        body = linked(body)
                    ser = ser_cls(data=body, context=ctx)
                    ser.is_valid(raise_exception=True)
                    saved = ser.save(floor_plan=plan)
                    may(key, "add", saved)
                    written.append((key, saved))
                    if isinstance(draft_key, str) and draft_key:
                        area_keys[draft_key] = str(saved.pk)
            if crop is not None:
                for key, obj in written:
                    if snaps.classify(key, obj, crop) != "in":
                        raise ValidationError({key: [
                            f"{obj} would leave the view. Move it on {plan.name}."
                        ]})
            # New cables (Connect to…), then every route: one computed here
            # sees the tiles and trays saved.
            made = self._bulk_cables(request, cables_spec)
            paths_spec["upsert"] += new_paths
            paths_out = self._bulk_cable_paths(
                request, plan, crop, paths_spec, tray_keys, new_cables=made,
            )
        from auth_api import rbac

        tenant = self._tenant_or_403()

        def seen(qs, slug):
            # As the contents read lists them: the rows the user may view.
            return rbac.restrict_queryset(qs, request.user, tenant, slug, "view")

        ctx = {"request": request}
        # The plan's rows afterwards; its trays as ``tray_rows`` (``trays``
        # answers the new trays' keys).
        out = {}
        for key, out_key, rows, ser_cls in (
            ("tiles", "tiles", _plan_tiles(plan), FloorPlanTileSerializer),
            ("areas", "areas", _plan_areas(plan), FloorPlanAreaSerializer),
            ("labels", "labels", _plan_labels(plan), FloorPlanLabelSerializer),
            ("walls", "walls", seen(
                plan.walls.select_related("material").order_by("label", "id"), "floorplanwall"),
             FloorPlanWallSerializer),
            ("raised_floors", "raised_floors", seen(
                plan.raised_floor_areas.order_by("y", "x", "id"), "floorplanraisedfloorarea",
            ), FloorPlanRaisedFloorAreaSerializer),
            ("trays", "tray_rows", seen(
                plan.trays.select_related("lane_set", "tray_type").prefetch_related("cables")
                .order_by(NATURAL_NAME, "id"),
                "floorplantray",
            ), FloorPlanTraySerializer),
        ):
            if crop is not None:
                pairs = snaps.in_crop(key, rows, crop)
                out[out_key] = snaps.view_data(
                    key, pairs,
                    ser_cls([o for o, _e in pairs], many=True, context=ctx).data, crop,
                )
            else:
                out[out_key] = ser_cls(rows, many=True, context=ctx).data
        # The routes written, when the save carried any.
        if paths_spec["upsert"] or paths_spec["delete"]:
            out["cable_paths"] = paths_out
        if trays_spec:
            out["trays"] = [{"key": k, "id": v} for k, v in tray_keys.items()]
        if cables_spec:
            out["cables"] = [{"key": k, "id": str(c.pk)} for k, c in made.items()]
        return Response(out)

    @staticmethod
    def _bulk_row_permission(request, tenant):
        """A ``bulk/`` save's check on a wall, raised floor or tray it
        writes: the row permission that kind's own endpoint asks for."""
        from auth_api import rbac

        slugs = {
            "walls": ("floorplanwall", "walls"),
            "raised_floors": ("floorplanraisedfloorarea", "raised floors"),
            "trays": ("floorplantray", "trays"),
        }

        def check(key, action, obj):
            if key not in slugs:
                return
            slug, noun = slugs[key]
            if not rbac.can_act_on(request.user, tenant, slug, action, obj):
                raise PermissionDenied(f"You may not {action} {noun} on this plan.")

        return check

    @staticmethod
    def _bulk_trays_spec(raw) -> list:
        """``bulk/``'s ``trays``: ``{"create": [{"key", "points", "level"?,
        "elevation_mm"?, "name"?, "kind"?, "tray_type_id"?}]}`` - new trays, each with the
        draft's ``key`` the save's ``cable_paths`` may name in
        ``tray_order``."""
        if raw in (None, ""):
            return []
        if not isinstance(raw, dict) or not isinstance(raw.get("create") or [], list):
            raise ValidationError({"trays": "An object with a create list."})
        rows = raw.get("create") or []
        keys = set()
        for item in rows:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str) \
                    or not item["key"]:
                raise ValidationError({"trays": "Each new tray has its key."})
            if item["key"] in keys:
                raise ValidationError({"trays": f"Key {item['key']} twice."})
            keys.add(item["key"])
        if len(rows) > 64:
            raise ValidationError({"trays": "At most 64 new trays in one save."})
        return rows

    def _bulk_trays(self, request, plan, crop, rows) -> dict:
        """Create a ``bulk/`` save's new trays (inside its transaction), each
        one the user may add. A tray without a name is called ``Run N``.
        Answers ``{key: new id}``."""
        import re as _re

        from auth_api import rbac

        from . import floor_plan_snapshots as snaps

        if not rows:
            return {}
        tenant = self._tenant_or_403()
        taken = set(plan.trays.values_list("name", flat=True))
        n = max(
            [int(m.group(1)) for name in taken if (m := _re.fullmatch(r"Run (\d+)", name))],
            default=0,
        )
        ctx = {"request": request, "floor_plan": plan}
        out = {}
        for item in rows:
            name = item.get("name") or ""
            if not name:
                n += 1
                name = f"Run {n}"
            points = item.get("points")
            if crop is not None and isinstance(points, list):
                points = [
                    [p[0] + crop.x, p[1] + crop.y] if isinstance(p, (list, tuple))
                    and len(p) == 2 and all(
                        isinstance(v, (int, float)) and not isinstance(v, bool) for v in p
                    ) else p
                    for p in points
                ]
            data = {"name": name, "points": points}
            # A null says "not known" and "no type", which a type does not
            # fill in; of the others it is the same as left out.
            for key in ("elevation_mm", "capacity", "width_mm", "side_height_mm",
                        "lane_set_id", "tray_type_id"):
                if key in item:
                    data[key] = item[key]
            for key in ("level", "kind", "color", "description", "lanes", "cable_ids"):
                if item.get(key) is not None:
                    data[key] = item[key]
            ser = FloorPlanTraySerializer(data=data, context=ctx)
            ser.is_valid(raise_exception=True)
            tray = ser.save(floor_plan=plan)
            if not rbac.can_act_on(request.user, tenant, "floorplantray", "add", tray):
                raise PermissionDenied("You may not add trays to this plan.")
            if crop is not None and snaps.classify("trays", tray, crop) != "in":
                raise ValidationError({"trays": [f"{tray} would leave the view."]})
            out[item["key"]] = str(tray.pk)
        return out

    @staticmethod
    def _bulk_cables_spec(raw) -> list:
        """``bulk/``'s ``cables``: ``{"create": [{"key", ...cable payload}]}``
        - new cables (Connect to…), each with the draft's ``key`` the
        save's ``cable_paths`` may name as ``cable``."""
        from .cable_routing import ROUTE_MAX

        if raw in (None, ""):
            return []
        if not isinstance(raw, dict) or not isinstance(raw.get("create") or [], list):
            raise ValidationError({"cables": "An object with a create list."})
        rows = raw.get("create") or []
        if len(rows) > ROUTE_MAX:
            raise ValidationError({"cables": f"At most {ROUTE_MAX} new cables in one save."})
        keys = set()
        for item in rows:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str) \
                    or not item["key"]:
                raise ValidationError({"cables": "Each new cable has its key."})
            if item["key"] in keys:
                raise ValidationError({"cables": f"Key {item['key']} twice."})
            keys.add(item["key"])
        return rows

    def _bulk_cables(self, request, rows) -> dict:
        """Make a ``bulk/`` save's new cables (inside its transaction): each
        validated as ``POST /api/cables/bulk-create/`` validates it, in a
        status that means planned work, and one the user may add - both
        ends inside their cable grant's sites. Any error writes nothing:
        a 400 with ``cables``, one error object per cable in order.
        Answers ``{key: cable}``."""
        from auth_api import rbac

        from .cable_scope import can_act_on_cable

        if not rows:
            return {}
        tenant = self._tenant_or_403()
        user = request.user
        if not rbac.has_action(user, tenant, "cable", "add"):
            raise PermissionDenied("You may not add cables.")
        payloads = [{k: v for k, v in r.items() if k != "key"} for r in rows]
        sers, errors = validate_cable_rows(
            payloads,
            lambda row: CableSerializer(data=row, context={"request": request}),
        )
        index = {id(p): i for i, p in enumerate(payloads)}
        for ser in sers:
            i = index[id(ser.initial_data)]
            status = ser.validated_data.get("status")
            if status is None or not status.is_planned:
                errors[i] = {
                    **errors[i], "status_id": ["Pick a status that means planned work."],
                }
        if any(errors):
            raise ValidationError({
                "detail": "Nothing was saved - fix the marked cables.",
                "cables": errors,
            })
        out = {}
        for row, ser in zip(rows, sers, strict=True):
            cable = ser.save(tenant=tenant)
            if not can_act_on_cable(user, tenant, "add", cable):
                raise PermissionDenied(
                    "Your cable permission does not cover every termination site."
                )
            out[row["key"]] = cable
        return out

    @staticmethod
    def _cable_paths_spec(raw) -> dict:
        """``bulk/``'s ``cable_paths``: ``{"upsert": [...], "delete": [...]}``.
        An upsert is ``{"cable", "legs"?, "kind"?, "tray_order"?, "version"?,
        "write_length"?, "replace_length"?, "cable_version"?, "riser"?}``
        (``riser``: a riser tile of this plan - the cable is routed between
        floors through it, :meth:`_bulk_riser_path`); a delete a cable id or
        ``{"cable", "version"?}`` (a route between floors loses both parts)."""
        if raw in (None, ""):
            raw = {}
        if not isinstance(raw, dict):
            raise ValidationError({"cable_paths": "An object of upsert/delete lists."})
        out = {}
        for op in ("upsert", "delete"):
            rows = raw.get(op) or []
            if not isinstance(rows, list):
                raise ValidationError({"cable_paths": f"{op} must be a list."})
            norm = []
            for item in rows:
                if op == "delete" and not isinstance(item, dict):
                    item = {"cable": item}
                if not isinstance(item, dict) or not item.get("cable"):
                    raise ValidationError({"cable_paths": f"Each {op} names its cable."})
                norm.append(item)
            out[op] = norm
        from .cable_routing import ROUTE_MAX

        if len(out["upsert"]) > ROUTE_MAX:
            raise ValidationError(
                {"cable_paths": f"At most {ROUTE_MAX} routes in one save."}
            )
        return out

    def _path_cables(self, request, plan, spec, known=None) -> dict:
        """The cables a ``cable_paths`` spec names, by id string: the plan's
        tenant's cables the user may view. An unknown or unseen one is a 400
        that reads alike. ``known`` (key → cable) are the cables the same
        save made."""
        import uuid as _uuid

        from .cable_scope import viewable_cable_ids
        from .models import Cable

        tenant = self._tenant_or_403()
        known = known or {}
        ids = {}
        for op in ("upsert", "delete"):
            for item in spec[op]:
                if str(item["cable"]) in known:
                    continue
                try:
                    ids[str(item["cable"])] = _uuid.UUID(str(item["cable"]))
                except ValueError:
                    raise ValidationError(
                        {"cable_paths": f"Unknown cable {item['cable']}."}
                    ) from None
        if not ids:
            return dict(known)
        found = {
            c.pk: c for c in Cable.objects.filter(tenant=plan.tenant, pk__in=ids.values())
        }
        seen = viewable_cable_ids(request.user, tenant, set(found))
        out = {}
        for key, pk_ in ids.items():
            if pk_ not in seen:
                raise ValidationError({"cable_paths": f"Unknown cable {key}."})
            out[key] = found[pk_]
        return {**out, **known}

    def _cable_path_conflicts(self, request, plan, crop, spec) -> list:
        """The cable paths (and cable lengths) of a ``bulk/`` save changed
        since the ``version`` sent with them, locked until the save ends."""
        from .cable_routing import path_data
        from .floor_plan_placement import changed_by, parse_version
        from .models import Cable, FloorPlanCablePath

        if not spec["upsert"] and not spec["delete"]:
            return []
        cables = self._path_cables(request, plan, spec)
        tenant = plan.tenant
        dx, dy = (-crop.x, -crop.y) if crop is not None else (0, 0)
        stored = {
            p.cable_id: p
            for p in FloorPlanCablePath.objects.select_for_update().filter(
                floor_plan=plan, cable_id__in=[c.pk for c in cables.values()]
            )
        }
        out = []
        for op in ("upsert", "delete"):
            for item in spec[op]:
                cable = cables[str(item["cable"])]
                stamp = parse_version(item.get("version"), "cable_paths")
                if stamp is not None:
                    p = stored.get(cable.pk)
                    if (p is None and op == "upsert") or (p is not None and p.updated_at != stamp):
                        out.append({
                            "kind": "cable_path",
                            "id": str(cable.pk),
                            "current": path_data(p, dx=dx, dy=dy) if p is not None else None,
                            "changed_by": changed_by(tenant, p.pk) if p is not None else "",
                        })
                cstamp = parse_version(item.get("cable_version"), "cable_paths")
                if op == "upsert" and cstamp is not None:
                    now = Cable.objects.select_for_update().filter(pk=cable.pk).first()
                    if now is not None and now.updated_at != cstamp:
                        out.append({
                            "kind": "cable",
                            "id": str(cable.pk),
                            "current": {
                                "length": float(now.length) if now.length is not None else None,
                                "length_unit": now.length_unit or "m",
                                "length_source": now.length_source,
                                "version": now.updated_at.isoformat(),
                            },
                            "changed_by": changed_by(tenant, now.pk),
                        })
        return out

    def _bulk_cable_paths(self, request, plan, crop, spec, tray_keys=None,
                          new_cables=None) -> list:
        """Write a ``bulk/`` save's cable paths (inside its transaction).

        Each cable must be one the user may change, and each path row one
        they may add, change or delete (``floorplancablepath``). An upsert
        without ``legs`` is routed here, against the tiles as saved; with
        ``legs`` (cells; the view's, through a view) the geometry is checked
        against the plan and measured here - lengths are never taken from
        the payload. ``write_length`` fills the cable's length when it is
        blank or computed; ``replace_length`` also replaces one a person
        entered. A ``tray_order`` entry may be the key of a tray the same
        save creates (``tray_keys``); a ``cable`` the key of a cable it made
        (``new_cables``, checked for ``add`` when made). Answers the paths
        written."""
        from auth_api import rbac

        from .cable_routing import (
            PlanRouter,
            delete_path,
            path_data,
            save_path,
            write_length,
        )
        from .cable_scope import can_act_on_cable
        from .models import FloorPlanCablePath

        if not spec["upsert"] and not spec["delete"]:
            return []
        user = request.user
        tenant = self._tenant_or_403()
        cables = self._path_cables(request, plan, spec, known=new_cables)
        made = {c.pk for c in (new_cables or {}).values()}
        for cable in {c.pk: c for c in cables.values()}.values():
            if cable.pk not in made and not can_act_on_cable(user, tenant, "change", cable):
                raise PermissionDenied(f"You may not change {cable}.")

        def allowed(action, row):
            if not rbac.can_act_on(user, tenant, "floorplancablepath", action, row):
                raise PermissionDenied(f"You may not {action} the route of {row.cable}.")

        ox, oy = (crop.x, crop.y) if crop is not None else (0, 0)
        for item in spec["delete"]:
            cable = cables[str(item["cable"])]
            row = FloorPlanCablePath.objects.filter(floor_plan=plan, cable=cable).first()
            if row is not None:
                allowed("delete", row)
                far = self._riser_far_row(row)
                delete_path(plan, cable)
                # The other floor's part of a route between floors goes too,
                # when the user may edit that floor.
                if far is not None and rbac.can_act_on(
                    user, tenant, "floorplan", "change", far.floor_plan
                ) and rbac.can_act_on(user, tenant, "floorplancablepath", "delete", far):
                    far.delete()
        router = PlanRouter(plan) if spec["upsert"] else None
        other_floors: dict = {}
        out = []
        for item in spec["upsert"]:
            cable = cables[str(item["cable"])]
            before = FloorPlanCablePath.objects.filter(floor_plan=plan, cable=cable).first()
            if before is not None:
                allowed("change", before)
            if item.get("riser"):
                out.append(self._bulk_riser_path(
                    request, plan, cable, item, router, other_floors, allowed, before, ox, oy,
                ))
                continue
            if tray_keys and isinstance(item.get("tray_order"), list):
                item = {**item, "tray_order": [
                    tray_keys.get(t, t) if isinstance(t, str) else t
                    for t in item["tray_order"]
                ]}
            if item.get("legs") is None:
                route = router.route(cable, tray_ids=item.get("tray_order"))
                if route is None:
                    raise ValidationError({"cable_paths": [
                        f"{cable}: both ends must be placed on this plan, on different tiles."
                    ]})
            else:
                legs = item["legs"]
                if crop is not None and isinstance(legs, list):
                    legs = [
                        {**leg, "points": [
                            [p[0] + ox, p[1] + oy] if isinstance(p, (list, tuple))
                            and len(p) >= 2 and all(
                                isinstance(v, (int, float)) and not isinstance(v, bool)
                                for v in p[:2]
                            ) else p
                            for p in (leg.get("points") or [])
                        ]} if isinstance(leg, dict) else leg
                        for leg in legs
                    ]
                try:
                    route = router.from_geometry(
                        cable, item.get("kind") or "trays", legs, item.get("tray_order") or [],
                    )
                except ValueError as exc:
                    raise ValidationError({"cable_paths": [f"{cable}: {exc}"]}) from None
            row = save_path(plan, cable, route)
            allowed("change" if before is not None else "add", row)
            if item.get("write_length") or item.get("replace_length"):
                write_length(cable, route["length_mm"], replace=bool(item.get("replace_length")))
            out.append(path_data(row, dx=-ox, dy=-oy))
        return out

    @staticmethod
    def _riser_far_row(row):
        """The other floor's part of a stored route between floors, or None."""
        from .cable_routing import riser_partner
        from .models import FloorPlanCablePath

        if row.riser_id is None:
            return None
        pair = riser_partner(row.riser)
        if pair is None:
            return None
        return FloorPlanCablePath.objects.select_related("floor_plan").filter(
            floor_plan_id=pair.floor_plan_id, cable_id=row.cable_id, riser=pair
        ).first()

    def _bulk_riser_path(self, request, plan, cable, item, router, other_floors, allowed,
                         before, ox, oy) -> dict:
        """A ``bulk/`` upsert with ``riser``: the cable routed between floors
        through that riser of this plan, against the tiles as saved - a row
        here and one on the floor the riser pairs with, which the user must
        be allowed to change too. Lengths are worked out here."""
        import uuid as _uuid

        from auth_api import rbac

        from .cable_routing import path_data, save_riser_route, write_length
        from .models import FloorPlanCablePath

        user = request.user
        tenant = self._tenant_or_403()
        try:
            only = _uuid.UUID(str(item["riser"]))
        except ValueError:
            raise ValidationError({"cable_paths": [f"{cable}: unknown riser."]}) from None
        res = router.via_riser(
            cable, routers=other_floors, only=only,
            allow=lambda p: rbac.can_act_on(user, tenant, "floorplan", "view", p),
        )
        if res is None:
            raise ValidationError({"cable_paths": [
                f"{cable}: no riser of this floor joins it to its other end."
            ]})
        far_plan = res["far_plan"]
        if not rbac.can_act_on(user, tenant, "floorplan", "change", far_plan):
            raise PermissionDenied(f"You may not change {far_plan.name}.")
        far_before = FloorPlanCablePath.objects.filter(floor_plan=far_plan, cable=cable).first()
        if far_before is not None:
            allowed("change", far_before)
        near_row, far_row = save_riser_route(plan, cable, res)
        allowed("change" if before is not None else "add", near_row)
        allowed("change" if far_before is not None else "add", far_row)
        if item.get("write_length") or item.get("replace_length"):
            write_length(cable, res["length_mm"], replace=bool(item.get("replace_length")))
        return path_data(near_row, dx=-ox, dy=-oy)

    @staticmethod
    def _view_rows_editable(view, plan, crop, kinds, specs, row) -> None:
        """Through a live view, an update or a delete takes only a row of
        the source wholly inside the view: one crossing its edge is locked
        there, one outside it is not the view's."""
        from . import floor_plan_snapshots as snaps

        for key, rel, _ser, noun in kinds:
            for op in ("update", "delete"):
                for item in specs[key][op]:
                    pk_ = item.get("id") if isinstance(item, dict) else item
                    obj = row(rel, pk_)
                    if obj is None:
                        continue
                    where = snaps.classify(key, obj, crop)
                    if where == "edge":
                        raise ValidationError({key: [
                            f"{obj} crosses the edge of {view.name}. "
                            f"Edit it on {plan.name}."
                        ]})
                    if where is None:
                        raise ValidationError({key: [f"Unknown {noun} {pk_}."]})

    def _bulk_conflicts(self, request, plan, kinds, specs) -> list:
        """The rows of a ``bulk/`` save whose stored ``updated_at`` is not the
        ``version`` sent with them, locked until the save ends."""
        import uuid as _uuid

        from .floor_plan_placement import changed_by, parse_version

        tenant = _get_active_tenant(request)
        readers = {"tiles": _plan_tiles, "areas": _plan_areas, "labels": _plan_labels}
        for key, rel, _ser, _noun in kinds:
            readers.setdefault(key, lambda _plan, rel=rel: rel.all())
        out = []
        for key, rel, ser_cls, noun in kinds:
            based = {}
            for op in ("update", "delete"):
                for item in specs[key][op]:
                    if not isinstance(item, dict) or not item.get("version"):
                        continue
                    try:
                        oid = _uuid.UUID(str(item.get("id")))
                    except (ValueError, TypeError):
                        continue
                    based[oid] = (parse_version(item["version"], key), op)
            if not based:
                continue
            stored = dict(
                rel.select_for_update().filter(pk__in=list(based))
                .values_list("pk", "updated_at")
            )
            stale = [
                oid for oid, (stamp, op) in based.items()
                if (oid not in stored and op == "update")
                or (oid in stored and stored[oid] != stamp)
            ]
            if not stale:
                continue
            now = list(readers[key](plan).filter(pk__in=stale))
            data = {
                row["id"]: row
                for row in ser_cls(now, many=True, context={"request": request}).data
            }
            for oid in stale:
                out.append({
                    "kind": noun,
                    "id": str(oid),
                    "current": data.get(str(oid)),
                    "changed_by": changed_by(tenant, oid),
                })
        return out

    def _rack_floor(self, request, plan, lock=False):
        """The plan's tiles for ``api/floor_plan_rows``, as the reader sees
        them (``contents/``), and its walls. ``lock`` holds the tiles for a
        write."""
        from auth_api import rbac

        from .floor_plan_rows import Floor

        tenant = _get_active_tenant(request)

        def seen(qs, slug):
            return rbac.restrict_queryset(qs, request.user, tenant, slug, "view")

        tiles = seen(_plan_tiles(plan), "floorplantile")
        if lock:
            tiles = tiles.select_for_update(of=("self",))
        return Floor(plan, tiles, request.user, tenant), list(
            seen(plan.walls.select_related("material").order_by("label", "id"), "floorplanwall")
        )

    @action(detail=True, methods=["get"], url_path="overlaps")
    def overlaps(self, request, pk=None):
        """The racks and cabinets that overlap at their real size, with how
        far in mm (``overlaps``), and the tiles drawn at another size than
        what they stand for (``other_size``, in cells). One without a width
        and depth, of its own or its type's, is in neither."""
        from .floor_plan_rows import overlaps

        plan, _crop = self._resolved(self.get_object())
        return Response(overlaps(self._rack_floor(request, plan)[0]))

    @action(detail=True, methods=["post"], url_path="fit-to-size")
    def fit_to_size(self, request, pk=None):
        """Give tiles the real size of their rack or cabinet, about their own
        middle: ``{"tiles": [ids]}``. Also a device's on a free plan.
        ``{"dry_run": true}`` only answers the new places."""
        from .floor_plan_rows import fit_to_size

        plan = self.get_object()
        self._not_on_view(plan, "The layout")
        dry = request.data.get("dry_run") in (True, "true", "1", 1)
        with transaction.atomic():
            floor, _walls = self._rack_floor(request, plan, lock=not dry)
            return Response(fit_to_size(floor, request.data, dry))

    @action(detail=True, methods=["post"], url_path="line-up")
    def line_up(self, request, pk=None):
        """Put a row of racks side by side at their real widths, fronts in
        line: ``{"tiles": [ids], "keep"?, "gap_mm"?, "dry_run"?}``. One id
        stands for the row that rack is in, several are the row. ``keep`` is
        what stays where it is: ``start`` (the left end, or the top one of a
        row that runs up and down), ``middle`` or ``end``. ``gap_mm`` is the
        gap between two racks, 0 to 2000. Answers each place, and
        ``in_the_way``: a ``tile``, ``wall`` or ``door`` the row would then
        meet, or the plan's ``edge``. Nothing is written past the edge, nor
        onto another tile of a grid plan.
        ``{"dry_run": true}`` changes nothing."""
        from .floor_plan_rows import line_up

        plan = self.get_object()
        self._not_on_view(plan, "The layout")
        dry = request.data.get("dry_run") in (True, "true", "1", 1)
        with transaction.atomic():
            floor, walls = self._rack_floor(request, plan, lock=not dry)
            return Response(line_up(floor, walls, request.data, dry))

    @action(detail=True, methods=["post"], url_path="snap-all")
    def snap_all(self, request, pk=None):
        """Bring every tile back onto the grid and make the plan a grid plan:
        a quarter turn, whole cells, inside the grid. Racks and cabinets at
        their real size keep their place and size. ``{"dry_run": true}``
        changes nothing and answers what would move and which tiles would
        then overlap; without it the tiles are snapped (each audited) and
        the plan's ``layout_mode`` becomes ``grid``."""
        plan = self.get_object()
        self._not_on_view(plan, "The layout")
        dry = request.data.get("dry_run") in (True, "true", "1", 1)
        tiles = list(_plan_tiles(plan))
        snapped = {t.pk: _snap_tile(t, plan) for t in tiles}
        moved = [
            t for t in tiles
            if snapped[t.pk] != (t.x, t.y, t.width, t.height, t.orientation)
        ]
        # A device that hangs takes no floor space.
        solid = [
            t for t in tiles
            if not (t.tile_type_id and t.tile_type.is_zone) and t.mount == "floor"
        ]
        hits = set()
        for i, a in enumerate(solid):
            ax, ay, aw, ah, _ = snapped[a.pk]
            for b in solid[i + 1:]:
                bx, by, bw, bh, _ = snapped[b.pk]
                # Places are kept to 0.001 cell: a hair is a touch.
                if ax < bx + bw - 0.005 and bx < ax + aw - 0.005 \
                        and ay < by + bh - 0.005 and by < ay + ah - 0.005:
                    hits.update((a.pk, b.pk))
        from .floor_plan_placement import HIDDEN, TileLinks

        # A collision names a tile by its label, else its object - Hidden
        # when the user may not view that object (#453).
        links = TileLinks(request.user, _get_active_tenant(request))
        clashing = [t for t in solid if t.pk in hits]
        links.prime(clashing)
        collisions = [
            {"id": str(t.pk), "name": t.label or (
                HIDDEN if links.hidden(t) else str(t.linked_object or "")
            ) or str(t)}
            for t in clashing
        ]
        if dry:
            return Response({
                "layout_mode": plan.layout_mode, "moved": len(moved),
                "collisions": collisions,
            })
        with transaction.atomic():
            for t in moved:
                t.x, t.y, t.width, t.height, t.orientation = snapped[t.pk]
                t.save()
            if plan.layout_mode != "grid":
                plan.layout_mode = "grid"
                plan.save(update_fields=["layout_mode", "updated_at"])
        return Response({
            "layout_mode": plan.layout_mode, "moved": len(moved),
            "collisions": collisions,
            "tiles": FloorPlanTileSerializer(
                _plan_tiles(plan), many=True, context={"request": request}
            ).data,
        })


class SiteMarkerViewSet(TenantScopedViewSet):
    """Free markers on the geographic Site map (tile-type / device-role
    vocabulary, like unlinked floor-plan tiles). Tenant-scoped; audited."""

    queryset = SiteMarker.objects.select_related(
        "tile_type", "role_type"
    ).order_by(natural("label"))
    serializer_class = SiteMarkerSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        # super() applies the tenant filter + row restrictions; ?tile_type=
        # then narrows that authorised set for the floor-tile-type detail
        # page ("which markers on the world map use this type").
        qs = super().get_queryset()
        if self.request:
            tile_type = self.request.query_params.get("tile_type")
            if tile_type:
                qs = qs.filter(tile_type_id=tile_type)
        return qs


class FloorPlanStackViewSet(TenantScopedViewSet):
    """Floor plans as users see them - a building or hall and its floors
    (``FloorPlanStack``). Follows the ``floorplan`` permission and its site
    scope. Filters: ``?location=``, ``?site=`` (site-wide floor plans and
    those of its locations), ``?site_wide=1``, ``?tag=<slug>``, ``?search=``
    (also matches floor names). Actions: ``floors/`` adds a floor,
    ``reorder/`` orders them, ``merge/`` moves other floor plans' floors in;
    a delete takes the floors with it."""

    queryset = (
        FloorPlanStack.objects.select_related("site", "location", "location__site")
        .prefetch_related(TAGS)
        .order_by(NATURAL_NAME, "pk")
    )
    serializer_class = FloorPlanStackSerializer
    pagination_class = StandardPagination
    rbac_object_type = "floorplan"
    rbac_action_map = {"floors": "add", "reorder": "change", "merge": "change"}

    def _floors_qs(self, action="view"):
        from auth_api import rbac

        tenant = _get_active_tenant(self.request)
        qs = FloorPlan.objects.filter(tenant=tenant).order_by("floor_order", "name", "pk")
        return rbac.restrict_queryset(qs, self.request.user, tenant, "floorplan", action)

    def get_queryset(self):
        from .topology_views import _uuid_param

        qs = super().get_queryset()
        if not self.request:
            return qs
        qs = qs.prefetch_related(
            Prefetch("floors", queryset=self._floors_qs().select_related("source"),
                     to_attr="visible_floors")
        )
        params = self.request.query_params
        s = params.get("search", "").strip()
        if s:
            qs = qs.filter(
                Q(name__icontains=s) | Q(description__icontains=s)
                | Q(pk__in=self._floors_qs().filter(name__icontains=s).values("stack_id"))
            )
        location = _uuid_param(params, "location")
        if location:
            qs = qs.filter(location_id=location)
        site = _uuid_param(params, "site")
        if site:
            qs = qs.filter(site_id=site)
        if params.get("site_wide") in ("1", "true"):
            qs = qs.filter(location__isnull=True)
        tag_slugs = [t for t in params.getlist("tag") if t]
        for slug in tag_slugs:
            qs = qs.filter(tags__slug=slug)
        if tag_slugs:
            qs = qs.distinct()
        return qs

    def destroy(self, request, *args, **kwargs):
        """Delete the floor plan and every floor of it. Refused when one of
        its floors is outside what the user may delete."""
        stack = self.get_object()
        floors = list(FloorPlan.objects.filter(stack=stack))
        allowed = set(
            self._floors_qs("delete").filter(stack=stack).values_list("pk", flat=True)
        )
        if any(p.pk not in allowed for p in floors):
            raise PermissionDenied("You may not delete every floor of this floor plan.")
        from .floor_plan_snapshots import refuse_while_viewed

        refuse_while_viewed(floors)
        with transaction.atomic():
            for plan in floors:
                plan.delete()
            stack.delete()
        return Response(status=drf_status.HTTP_204_NO_CONTENT)

    def _reload(self, stack):
        return self.get_queryset().get(pk=stack.pk)

    @action(detail=True, methods=["post"], url_path="floors")
    def floors(self, request, pk=None):
        """Add a floor: ``{"name", "position"?, "copy_from"?, "below"?,
        "same_footprint"?, "copy_walls"?, "copy_background"?}``.
        ``position`` is its place in the floor order (0 = lowest; default on
        top, or with ``below`` at the bottom: a basement); ``copy_from`` (a
        floor of this floor plan) lends its grid size and scale.
        ``same_footprint`` makes the floor plan aligned and the floor a level
        sharing ``copy_from``'s footprint, with its outer walls and
        background copied on request (``floor_stacks.add_floor``). Answers
        the new floor."""
        from auth_api import rbac

        from .floor_stacks import add_floor
        from .topology_views import _uuid_param

        tenant = self._tenant_or_403()
        # "add" leaves the row unrestricted: the floor plan must be one the
        # user may see, and the new floor one they may add (site scope).
        stack = rbac.restrict_queryset(
            FloorPlanStack.objects.filter(tenant=tenant), request.user, tenant,
            "floorplan", "view",
        ).filter(pk=self.get_object().pk).first()
        if stack is None:
            raise NotFound()
        body = request.data
        position = body.get("position")
        if position is not None:
            try:
                position = int(position)
            except (TypeError, ValueError):
                raise ValidationError({"position": ["A whole number."]}) from None
        copy_from = None
        if body.get("copy_from"):
            cid = _uuid_param({"copy_from": body.get("copy_from")}, "copy_from")
            copy_from = self._floors_qs().filter(pk=cid, stack=stack).first() if cid else None
            if copy_from is None:
                raise ValidationError({"copy_from": ["Pick a floor of this floor plan."]})
        name = body.get("name")

        def flag(key) -> bool:
            v = body.get(key)
            return v is True or (isinstance(v, str) and v.lower() in ("1", "true"))

        same = flag("same_footprint")
        with transaction.atomic():
            plan = add_floor(stack, name if isinstance(name, str) else "",
                             position=position, copy_from=copy_from,
                             below=flag("below"), same_footprint=same,
                             copy_walls=same and flag("copy_walls"),
                             copy_background=same and flag("copy_background"))
            walls = FloorPlanWall.objects.filter(floor_plan=plan)
            if walls.exists() and rbac.restrict_queryset(
                walls, request.user, tenant, "floorplanwall", "add",
            ).count() != walls.count():
                raise PermissionDenied("You may not add walls to this floor.")
            if not rbac.restrict_queryset(
                FloorPlan.objects.filter(pk=plan.pk), request.user, tenant,
                "floorplan", "add",
            ).exists():
                raise PermissionDenied(
                    "The created or updated object is outside your permission scope."
                )
        plan = FloorPlan.objects.select_related("site", "location", "stack") \
            .get(pk=plan.pk)
        return Response(
            FloorPlanSerializer(plan, context=self.get_serializer_context()).data,
            status=drf_status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="reorder")
    def reorder(self, request, pk=None):
        """Order the floors: ``{"order": [<every floor id, lowest first>]}``."""
        from .floor_stacks import reorder

        stack = self.get_object()
        order = request.data.get("order")
        if not isinstance(order, list):
            raise ValidationError({"order": ["A list of floor ids."]})
        allowed = set(self._floors_qs("change").filter(stack=stack).values_list("pk", flat=True))
        if FloorPlan.objects.filter(stack=stack).exclude(pk__in=allowed).exists():
            raise PermissionDenied("You may not change every floor of this floor plan.")
        reorder(stack, order)
        return Response(self.get_serializer(self._reload(stack)).data)

    @action(detail=True, methods=["post"], url_path="merge")
    def merge(self, request, pk=None):
        """Move every floor of other floor plans at the same site into this
        one: ``{"stacks": [<ids>]}``. Refused, with the clashes listed, when
        two floors would share a name. The emptied floor plans go."""
        from auth_api import rbac

        from .floor_stacks import merge_stacks
        from .topology_views import _uuid_param

        tenant = self._tenant_or_403()
        target = self.get_object()
        raw = request.data.get("stacks")
        if not isinstance(raw, list) or not raw:
            raise ValidationError({"stacks": ["Pick at least one other floor plan."]})
        ids = set()
        for x in raw:
            sid = _uuid_param({"id": x}, "id") if isinstance(x, str) else None
            if not sid:
                raise ValidationError({"stacks": ["Unknown floor plan."]})
            ids.add(sid)
        sources = list(
            rbac.restrict_queryset(
                FloorPlanStack.objects.filter(tenant=tenant, pk__in=ids)
                .select_related("site", "location", "location__site"),
                request.user, tenant, "floorplan", "change",
            ).order_by(NATURAL_NAME, "pk")
        )
        if len(sources) != len(ids):
            raise ValidationError({"stacks": ["Unknown floor plan."]})
        moving = FloorPlan.objects.filter(stack__in=sources)
        allowed = set(
            self._floors_qs("change").filter(stack__in=sources).values_list("pk", flat=True)
        )
        if moving.exclude(pk__in=allowed).exists():
            raise PermissionDenied("You may not change every floor of those floor plans.")
        moved = list(moving.values_list("pk", flat=True))
        with transaction.atomic():
            merge_stacks(target, sources)
            self._assert_bulk_write_in_site_scope([target.pk])
            if not rbac.restrict_queryset(
                FloorPlan.objects.filter(pk__in=moved), request.user, tenant,
                "floorplan", "change",
            ).count() == len(moved):
                raise PermissionDenied(
                    "This update would move objects outside your permission scope."
                )
        return Response(self.get_serializer(self._reload(target)).data)


class _ViaViewMixin:
    """Writes of a row drawn on a plan made through a live view: with
    ``?via=<view id>`` (or a create whose ``floor_plan_id`` is the view), the
    payload is in the view's cells. It is moved into the source's cells and
    written to the source's row with the same serializer, permissions,
    version check and change log; an update or delete takes only a row
    wholly inside the view, and the row must stay inside it. The answer is
    in the view's cells."""

    #: The contents key of the rows (``tiles``, ``walls``...).
    snapshot_kind = ""

    def _via(self):
        import uuid as _uuid

        from auth_api import rbac

        from . import floor_plan_snapshots as snaps
        from .topology_views import _uuid_param

        request = self.request
        vid = _uuid_param(request.query_params, "via")
        if vid is None and self.action == "create" and hasattr(request.data, "get"):
            try:
                fp = _uuid.UUID(str(request.data.get("floor_plan_id")))
            except (TypeError, ValueError):
                fp = None
            if fp is not None and FloorPlan.objects.filter(pk=fp, kind="view").exists():
                vid = fp
        if vid is None:
            return None
        tenant = self._tenant_or_403()
        view = rbac.restrict_queryset(
            FloorPlan.objects.filter(tenant=tenant, pk=vid, kind="view")
            .select_related("source"),
            request.user, tenant, "floorplan", "view",
        ).first()
        if view is None:
            raise ValidationError({"via": ["Unknown view."]})
        src, crop = snaps.resolve(view)
        if crop is None:
            raise ValidationError({"via": ["The plan this view showed is gone."]})
        if src.tenant_id != tenant.pk or not rbac.restrict_queryset(
            FloorPlan.objects.filter(pk=src.pk), request.user, tenant, "floorplan", "change"
        ).exists():
            raise PermissionDenied(f"You may not change {src.name}, the plan this view shows.")
        return view, src, crop

    def _view_body(self, crop):
        from . import floor_plan_snapshots as snaps

        data = self.request.data
        body = dict(data.items()) if hasattr(data, "items") else {}
        return snaps.shift(self.snapshot_kind, body, crop.x, crop.y)

    def _view_out(self, data, crop):
        from . import floor_plan_snapshots as snaps

        return snaps.shift(self.snapshot_kind, data, -crop.x, -crop.y)

    def _stays_in(self, view, src, crop, obj):
        from . import floor_plan_snapshots as snaps

        if obj.floor_plan_id != src.pk:
            raise ValidationError({"floor_plan_id": [f"Not a row of {src.name}."]})
        where = snaps.classify(self.snapshot_kind, obj, crop)
        if where == "edge":
            raise ValidationError({"detail": [
                f"{obj} crosses the edge of {view.name}. Edit it on {src.name}."
            ]})
        if where is None:
            raise ValidationError({"detail": [f"{obj} is outside {view.name}."]})

    def _via_cause(self, view):
        from audit.context import cause

        return cause(f"Through the view {view.name}"[:255])

    def create(self, request, *args, **kwargs):
        via = self._via()
        if via is None:
            return super().create(request, *args, **kwargs)
        view, src, crop = via
        body = self._view_body(crop)
        body["floor_plan_id"] = str(src.pk)
        with transaction.atomic(), self._via_cause(view):
            ser = self.get_serializer(data=body)
            ser.is_valid(raise_exception=True)
            self.perform_create(ser)
            self._stays_in(view, src, crop, ser.instance)
            response = Response(ser.data, status=drf_status.HTTP_201_CREATED)
            self._assert_write_in_site_scope(response, "add")
        return Response(self._view_out(ser.data, crop), status=drf_status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        via = self._via()
        if via is None:
            return super().update(request, *args, **kwargs)
        view, src, crop = via
        partial = kwargs.pop("partial", False)
        body = self._view_body(crop)
        body.pop("floor_plan_id", None)
        body.pop("version", None)
        with transaction.atomic(), self._via_cause(view):
            instance = self.get_object()
            self._stays_in(view, src, crop, instance)
            conflict = self._version_conflict(request, instance) \
                if hasattr(self, "_version_conflict") else None
            if conflict is not None:
                for c in conflict.data.get("conflicts", []):
                    if c.get("current"):
                        c["current"] = self._view_out(c["current"], crop)
                return conflict
            ser = self.get_serializer(instance, data=body, partial=partial)
            ser.is_valid(raise_exception=True)
            self.perform_update(ser)
            self._stays_in(view, src, crop, ser.instance)
            self._assert_write_in_site_scope(Response(ser.data), "change")
        return Response(self._view_out(ser.data, crop))

    def destroy(self, request, *args, **kwargs):
        via = self._via()
        if via is None:
            return super().destroy(request, *args, **kwargs)
        view, src, crop = via
        with transaction.atomic(), self._via_cause(view):
            instance = self.get_object()
            self._stays_in(view, src, crop, instance)
            conflict = self._version_conflict(request, instance) \
                if hasattr(self, "_version_conflict") else None
            if conflict is not None:
                return conflict
            self.perform_destroy(instance)
        return Response(status=drf_status.HTTP_204_NO_CONTENT)


class _VersionCheckMixin:
    """Single writes of a row drawn on a plan may carry the ``version`` (its
    ``updated_at``) they were based on - in the body, or ``?version=`` on a
    delete. A row changed since answers 409 with the row as it is now, and
    nothing is written. Without a version the write goes through as before."""

    def _version_conflict(self, request, instance):
        from .floor_plan_placement import changed_by, parse_version

        raw = request.query_params.get("version")
        if raw is None and hasattr(request.data, "get"):
            raw = request.data.get("version")
        stamp = parse_version(raw)
        if stamp is None:
            return None
        stored = (
            type(instance).objects.select_for_update()
            .filter(pk=instance.pk).values_list("updated_at", flat=True).first()
        )
        if stored == stamp:
            return None
        return Response(
            {"detail": "Changed elsewhere since you opened the plan.",
             "conflicts": [{
                 "kind": type(instance).__name__.removeprefix("FloorPlan").lower(),
                 "id": str(instance.pk),
                 "current": self.get_serializer(instance).data,
                 "changed_by": changed_by(_get_active_tenant(request), instance.pk),
             }]},
            status=drf_status.HTTP_409_CONFLICT,
        )

    def update(self, request, *args, **kwargs):
        with transaction.atomic():
            conflict = self._version_conflict(request, self.get_object())
            if conflict is not None:
                return conflict
            return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        with transaction.atomic():
            conflict = self._version_conflict(request, self.get_object())
            if conflict is not None:
                return conflict
            return super().destroy(request, *args, **kwargs)


_TILE_LINK_SLUGS = {
    "rack": "rack", "cabinet": "cabinet", "device": "device",
    "cooling_source": "coolingsource",
}


def _may_view_link(user, tenant, slug: str, pk: str) -> bool:
    """Whether ``user`` may view the linked object a tile filter names. A
    malformed id is simply not viewable."""
    import uuid

    from auth_api import rbac

    try:
        key = uuid.UUID(str(pk))
    except ValueError:
        return False
    return rbac.ViewableRows(user, tenant).may_view(slug, key)


class FloorPlanTileViewSet(_ViaViewMixin, _VersionCheckMixin, TenantScopedViewSet):
    """Tiles are scoped through their plan's tenant (they carry no tenant FK
    themselves) - same shape as ModuleInterfaceTemplateViewSet."""

    snapshot_kind = "tiles"
    queryset = (
        FloorPlanTile.objects.select_related(*TILE_RELATED)
        .prefetch_related(*TILE_PREFETCH).order_by("y", "x")
    )
    serializer_class = FloorPlanTileSerializer
    pagination_class = StandardPagination
    tenant_field = None

    def get_queryset(self):
        from auth_api import rbac

        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(floor_plan__tenant=tenant)
        if self.request:
            for param, field in (
                ("floor_plan", "floor_plan_id"),
                ("rack", "rack_id"),
                ("cabinet", "cabinet_id"),
                ("device", "device_id"),
                ("cooling_source", "cooling_source_id"),
                # "Where is this tile type placed" - the floor-tile-type
                # detail page's Tiles tab.
                ("tile_type", "tile_type_id"),
            ):
                val = self.request.query_params.get(param)
                if val:
                    # "Where is this object placed" answers nothing about an
                    # object the reader may not view (#453).
                    slug = _TILE_LINK_SLUGS.get(param)
                    if slug and not _may_view_link(self.request.user, tenant, slug, val):
                        return qs.none()
                    qs = qs.filter(**{field: val})
                    if slug:
                        # ... nor about a plan the reader may not view.
                        qs = qs.filter(floor_plan__in=rbac.restrict_queryset(
                            FloorPlan.objects.filter(tenant=tenant), self.request.user,
                            tenant, "floorplan", "view",
                        ))
        return restrict_for_view(self, qs)

    def perform_create(self, serializer):
        if serializer.validated_data.get("floor_plan") is None:
            raise ValidationError({"floor_plan_id": "This field is required."})
        serializer.save()

    @action(detail=True, methods=["get", "post"], url_path="through")
    def through(self, request, pk=None):
        """A riser on a floor plan with aligned floors: the levels it runs
        through. ``GET`` lists the other levels (``[{id, name, tile}]``,
        ``tile`` the riser standing at its place there, or null); ``POST
        {"floors": [ids]}`` places a riser at its place on each level named
        that has none and takes it off the others (floor_stacks.riser_through).
        Risers at one place pair on their own. Needs floor plan tile change
        here, add on the levels it reaches and delete on those it leaves."""
        from auth_api import rbac

        from .floor_stacks import riser_through, shaft_levels

        tenant = self._tenant_or_403()
        tile = self.get_object()
        if tile.floor_plan.kind == "view":
            raise ValidationError("Set a riser's levels on its own plan.")

        def visible_floors():
            return set(rbac.restrict_queryset(
                FloorPlan.objects.filter(tenant=tenant), request.user, tenant,
                "floorplan", "view",
            ).values_list("pk", flat=True))

        if request.method == "POST":
            floors = request.data.get("floors")
            if not isinstance(floors, list):
                raise ValidationError({"floors": ["A list of level ids."]})
            seen = visible_floors()

            def may_add(plan):
                return plan.pk in seen and rbac.has_action(
                    request.user, tenant, "floorplantile", "add")

            def may_delete(t):
                return t.floor_plan_id in seen and rbac.restrict_queryset(
                    FloorPlanTile.objects.filter(pk=t.pk), request.user, tenant,
                    "floorplantile", "delete",
                ).exists()

            with transaction.atomic():
                levels = riser_through(tile, floors, may_add=may_add, may_delete=may_delete)
                made = FloorPlanTile.objects.filter(
                    pk__in=[lv["tile"].pk for lv in levels if lv["tile"] is not None])
                if rbac.restrict_queryset(
                    made, request.user, tenant, "floorplantile", "add",
                ).count() != made.count():
                    raise PermissionDenied(
                        "The created or updated object is outside your permission scope."
                    )
        else:
            levels = shaft_levels(tile)
        seen = visible_floors()
        return Response({"levels": [
            {"id": str(lv["floor"].pk), "name": lv["floor"].name,
             "tile": str(lv["tile"].pk) if lv["tile"] is not None else None}
            for lv in levels if lv["floor"].pk in seen
        ]})


class FloorPlanTrayViewSet(TableListMixin, _ViaViewMixin, BulkEditMixin, TenantScopedViewSet):
    """Tray/conduit runs - scoped through their plan's tenant, like tiles.
    Filters: ``?floor_plan=``, ``?site=``, ``?tray_type=``, ``?search=``."""

    snapshot_kind = "trays"
    table_spec = list_specs.TRAY_TABLE
    queryset = FloorPlanTray.objects.select_related(
        "floor_plan__site", "lane_set", "tray_type"
    ).prefetch_related("cables").order_by(NATURAL_NAME, "pk")
    serializer_class = CableTraySerializer
    pagination_class = StandardPagination
    tenant_field = None
    bulk_edit = BulkEditSpec(
        fields=("tray_type_id", "kind", "color", "level", "width_mm", "side_height_mm",
                "capacity", "description"),
        tags=False,
    )
    #: Most trays one ``fill/`` answers for.
    FILL_MAX = 200

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(floor_plan__tenant=tenant)
        if self.is_table_view():
            # A row counts its cables and names its lanes, no more.
            qs = qs.defer("lane_set__placed", "points").prefetch_related(None).prefetch_related(
                Prefetch("cables", queryset=Cable.objects.only("pk")))
        if self.request:
            from .topology_views import _uuid_param

            params = self.request.query_params
            fp = params.get("floor_plan")
            if fp:
                qs = qs.filter(floor_plan_id=fp)
            for key, path in (("site", "floor_plan__site_id"), ("tray_type", "tray_type_id")):
                value = _uuid_param(params, key)
                if value:
                    qs = qs.filter(**{path: value})
            s = params.get("search", "").strip()
            if s:
                from auth_api import rbac

                plans = rbac.restrict_queryset(
                    FloorPlan.objects.filter(tenant=tenant, name__icontains=s),
                    self.request.user, tenant, "floorplan", "view")
                qs = qs.filter(
                    Q(name__icontains=s) | Q(kind__icontains=s) | Q(description__icontains=s)
                    | Q(tray_type__name__icontains=s) | Q(floor_plan__in=plans))
        return restrict_for_view(self, qs)

    def perform_create(self, serializer):
        if serializer.validated_data.get("floor_plan") is None:
            raise ValidationError({"floor_plan_id": "This field is required."})
        serializer.save()

    rbac_action_map = {
        **BulkEditMixin.rbac_action_map, "fill": "view", "run": "view", "layout": "view",
        "move_cables": "change",
    }

    @extend_schema(
        request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT,
        summary="Change several trays at once",
        description="`{ids: [id], fields: {tray_type_id?, replace_lanes?, kind?, color?, level?, "
        "width_mm?, side_height_mm?, capacity?, description?}}`. Each tray is written as its own "
        "PATCH would, all or none.",
    )
    @action(detail=False, methods=["post"], url_path="bulk-update")
    @versioned_bulk
    def bulk_update(self, request):
        """Row by row: a tray's height moves its cables' lengths and the
        devices on it, which a queryset update would skip."""
        from .tray_types import give_lanes

        ids = self._bulk_ids(request)
        fields = request.data.get("fields") or {}
        if not isinstance(fields, dict) or not fields:
            raise ValidationError({"fields": "Provide at least one field to update."})
        allowed = {*self.bulk_edit.fields, "replace_lanes"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValidationError({
                k: f"Not bulk-editable here. Allowed: {sorted(allowed)}" for k in sorted(unknown)})
        # A bulk edit clears a text with null.
        fields = {k: "" if v is None and k in ("kind", "color", "description") else v
                  for k, v in fields.items()}
        context = {**self.get_serializer_context(), "lanes_later": True}
        with transaction.atomic():
            trays = list(self.get_queryset().filter(pk__in=ids))
            was = {t.pk: t.type_values for t in trays}
            for tray in trays:
                ser = FloorPlanTraySerializer(tray, data=fields, partial=True, context=context)
                if not ser.is_valid():
                    raise ValidationError(ser.errors)
                ser.save()
            if fields.get("tray_type_id") and trays:
                give_lanes(trays, trays[0].tray_type, request.user, self._tenant_or_403(),
                           replace=fields.get("replace_lanes") is True, was=was)
            self._assert_bulk_write_in_site_scope([t.pk for t in trays])
        return Response({"updated": len(trays)})

    @extend_schema(
        parameters=[OpenApiParameter(
            "ids", OpenApiTypes.STR, required=True,
            description="The trays, by id, with commas between. At most 200.")],
        responses=OpenApiTypes.OBJECT,
        summary="How full the lanes of some trays are",
        description="`{results: [{id, lanes: [{id, name, x_mm, width_mm, cable_count, "
        "full_percent, high_mm, too_full}], full_percent, too_full}]}`, `full_percent` being "
        "that of the fullest lane. A tray without lanes has one.",
    )
    @action(detail=False, methods=["get"], url_path="fill")
    def fill(self, request):
        from . import tray_lanes

        raw = [x for x in request.query_params.get("ids", "").split(",") if x]
        if not raw or len(raw) > self.FILL_MAX:
            raise ValidationError({"ids": f"1 to {self.FILL_MAX} tray ids."})
        try:
            ids = {uuid.UUID(x) for x in raw}
        except ValueError:
            raise ValidationError({"ids": "Not an id."}) from None
        trays = self.get_queryset().filter(pk__in=ids).prefetch_related(None)
        return Response({"results": tray_lanes.fill_data(
            list(trays), request.user, self._tenant_or_403())})

    @extend_schema(
        methods=["GET"], responses=OpenApiTypes.OBJECT,
        summary="The run a tray belongs to",
        description="Every tray it joins, with branches: the direction, the lanes, the cables "
        "and how full each lane is.",
    )
    @extend_schema(
        methods=["PUT"], request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT,
        summary="Write the lanes of a run",
        description="`{lanes, trays?: [{id, lanes?, width_mm?, side_height_mm?}], placed?: "
        "[{cable, tray, lane, bundle}], lane_set?, name?, version?, dry_run?}`. Without "
        "`trays`: every tray of the run. `lanes: []` takes the lanes off. `dry_run` answers "
        "`{changed}`, the number of trays it would change, and writes nothing. A `version` "
        "from an older read is a 409.",
    )
    @action(detail=True, methods=["get", "put"], url_path="run")
    def run(self, request, pk=None):
        from . import tray_lanes

        tray = self.get_object()
        tenant = self._tenant_or_403()
        if request.method != "PUT":
            return Response(tray_lanes.run_data(tray, request.user, tenant))
        self._assert_changeable(tray)
        try:
            done = tray_lanes.write(tray, request.data, request.user, tenant)
        except tray_lanes.Changed:
            return Response(
                {"detail": "These trays were changed since you opened them."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        if request.data.get("dry_run"):
            return Response(done)
        tray = self.get_object()
        return Response({**tray_lanes.run_data(tray, request.user, tenant), **done})

    def _assert_changeable(self, tray):
        from auth_api import rbac

        if not rbac.can_act_on(
            self.request.user, self._tenant_or_403(), "floorplantray", "change", tray
        ):
            raise PermissionDenied("You may not change this tray.")

    @extend_schema(
        responses=OpenApiTypes.OBJECT, summary="Where each cable lies in a tray",
        description="Per cable its lane, its bundle and its middle, in mm from the left side "
        "and up from the floor, seen along the run from its start.",
    )
    @action(detail=True, methods=["get"], url_path="layout")
    def layout(self, request, pk=None):
        from . import tray_lanes

        return Response(tray_lanes.layout_data(
            self.get_object(), request.user, self._tenant_or_403()))

    @extend_schema(
        request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT,
        summary="Put cables in a lane by hand",
        description="`{cables: [id], lane: id or name or null, bundle?: number or id or "
        "\"new\", apply?: run | onward | tray}`. `lane: null` gives them back to automatic.",
    )
    @action(detail=True, methods=["post"], url_path="move-cables")
    def move_cables(self, request, pk=None):
        from . import tray_lanes

        tray = self.get_object()
        tenant = self._tenant_or_403()
        if not isinstance(request.data, dict):
            raise ValidationError("An object.")
        moved = tray_lanes.move(tray, request.data, request.user, tenant)
        return Response({
            "moved": moved, **tray_lanes.layout_data(tray, request.user, tenant)})


class TrayLaneSetViewSet(TenantScopedViewSet):
    """The lanes of runs of cable trays. Filters: ``?site=``,
    ``?floor_plan=``. Changing or deleting lanes that trays use also needs
    ``change`` on those trays. ``floor-plan-trays/<id>/run/`` reads and writes
    a run as a whole with the rights on trays alone."""

    queryset = TrayLaneSet.objects.select_related("site").order_by(NATURAL_NAME, "pk")
    serializer_class = TrayLaneSetSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        from .topology_views import _uuid_param

        qs = super().get_queryset().annotate(n_trays=Count("trays"))
        if not self.request:
            return qs
        for key, path in (("site", "site_id"), ("floor_plan", "trays__floor_plan_id")):
            value = _uuid_param(self.request.query_params, key)
            if value:
                qs = qs.filter(pk__in=TrayLaneSet.objects.filter(**{path: value}).values("pk"))
        return qs

    def perform_update(self, serializer):
        from .tray_lanes import may_change

        if "lanes" in serializer.validated_data:
            may_change(serializer.instance.trays.all(), self.request.user, self._tenant_or_403())
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        from .tray_lanes import may_change

        may_change(instance.trays.all(), self.request.user, self._tenant_or_403())
        super().perform_destroy(instance)


class FloorPlanWallViewSet(_ViaViewMixin, TenantScopedViewSet):
    """Wall polylines - scoped through their plan's tenant, like trays.
    Render-only geometry in v1: drawn in 2D, extruded in 3D, and deliberately
    NOT part of the cable-routing graph."""

    snapshot_kind = "walls"
    queryset = FloorPlanWall.objects.select_related("floor_plan", "material")
    serializer_class = FloorPlanWallSerializer
    pagination_class = StandardPagination
    tenant_field = None

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(floor_plan__tenant=tenant)
        if self.request:
            fp = self.request.query_params.get("floor_plan")
            if fp:
                qs = qs.filter(floor_plan_id=fp)
        return restrict_for_view(self, qs)

    def perform_create(self, serializer):
        if serializer.validated_data.get("floor_plan") is None:
            raise ValidationError({"floor_plan_id": "This field is required."})
        serializer.save()


class _FloorPlanChildViewSet(_ViaViewMixin, _VersionCheckMixin, TenantScopedViewSet):
    """Rows drawn on a plan - scoped through their plan's tenant, filtered by
    ``?floor_plan=``."""

    pagination_class = StandardPagination
    tenant_field = None

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(floor_plan__tenant=tenant)
        if self.request:
            from .topology_views import _uuid_param

            fp = _uuid_param(self.request.query_params, "floor_plan")
            if fp:
                qs = qs.filter(floor_plan_id=fp)
        return restrict_for_view(self, qs)

    def perform_create(self, serializer):
        if serializer.validated_data.get("floor_plan") is None:
            raise ValidationError({"floor_plan_id": "This field is required."})
        serializer.save()


class FloorPlanAreaViewSet(_FloorPlanChildViewSet):
    """Rooms, locations and plain areas drawn on a floor (rectangles turned
    about their centre, or polygons)."""

    queryset = FloorPlanArea.objects.select_related(
        "floor_plan", "room", "location__location_type", "area_type", "opens__stack"
    ).order_by("z", "created_at", "id")
    serializer_class = FloorPlanAreaSerializer
    snapshot_kind = "areas"


class FloorPlanLabelViewSet(_FloorPlanChildViewSet):
    """Free text on a floor, sized in millimetres on the floor."""

    queryset = FloorPlanLabel.objects.select_related("floor_plan", "opens__stack").order_by(
        "z", "created_at", "id"
    )
    serializer_class = FloorPlanLabelSerializer
    snapshot_kind = "labels"


class FloorPlanRaisedFloorAreaViewSet(_ViaViewMixin, TenantScopedViewSet):
    """Raised-floor rectangles - scoped through their plan's tenant, like
    trays. The plenum depth they carry feeds underfloor tray elevation in the
    3D room and the vertical-drop term in route-length estimation."""

    queryset = FloorPlanRaisedFloorArea.objects.select_related("floor_plan")
    serializer_class = FloorPlanRaisedFloorAreaSerializer
    snapshot_kind = "raised_floors"
    pagination_class = StandardPagination
    tenant_field = None

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        qs = self.queryset.filter(floor_plan__tenant=tenant)
        if self.request:
            fp = self.request.query_params.get("floor_plan")
            if fp:
                qs = qs.filter(floor_plan_id=fp)
        return restrict_for_view(self, qs)

    def perform_create(self, serializer):
        if serializer.validated_data.get("floor_plan") is None:
            raise ValidationError({"floor_plan_id": "This field is required."})
        serializer.save()


class PortReservationViewSet(TenantScopedViewSet):
    """Holds on single uncabled ports - the planning half of cabling that
    doesn't know its far end yet. Auto-released by CableTermination.save."""
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device"}

    queryset = PortReservation.objects.select_related(
        "claimed_by",
        "interface__device__site", "front_port__device__site",
        "rear_port__device__site", "console_port__device__site",
        "console_server_port__device__site", "power_port__device__site",
        "power_outlet__device__site", "aux_port__device__site",
        "power_feed__power_panel__site",
    ).order_by("-created_at")
    serializer_class = PortReservationSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request:
            return qs
        device = self.request.query_params.get("device")
        if device:
            qs = qs.filter(
                Q(interface__device_id=device)
                | Q(front_port__device_id=device)
                | Q(rear_port__device_id=device)
                | Q(console_port__device_id=device)
                | Q(console_server_port__device_id=device)
                | Q(power_port__device_id=device)
                | Q(power_outlet__device_id=device)
                | Q(aux_port__device_id=device)
            )
        kind = self.request.query_params.get("kind")
        if kind in PortReservation.POINT_FIELDS:
            qs = qs.filter(**{f"{kind}__isnull": False})
        claimed_by = self.request.query_params.get("claimed_by")
        if claimed_by:
            qs = qs.filter(claimed_by__username=claimed_by).filter(
                people_now().q("claimed_by"))
        return qs

    def perform_create(self, serializer):
        serializer.save(
            tenant=self._tenant_or_403(), claimed_by=self.request.user
        )


class CableRouteViewSet(TenantScopedViewSet):
    """Geographic duct/aerial/trench runs on the site map."""

    queryset = CableRoute.objects.prefetch_related("cables").order_by(NATURAL_NAME)
    serializer_class = CableRouteSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            cable = self.request.query_params.get("cable")
            if cable:
                qs = qs.filter(cables__id=cable)
        return qs
