"""REST API URLs - mounted under /api/.

Separate from api/urls.py (which routes the legacy HTML pages - now in
reference/) so the JSON endpoints have a clean namespace. New endpoints
just register a viewset on the router.
"""
from __future__ import annotations

from django.urls import include, path
from django.views.generic import RedirectView
from drf_spectacular.views import (
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from rest_framework.routers import DefaultRouter

from agents.views import mcp as agent_mcp
from audit.api import ChangeLogViewSet, JournalEntryViewSet
from audit.cleanup_api import sync_entries
from auth_api import (
    column_prefs,
    dashboard_prefs,
    layout_presets,
    prove,
    prove_setting,
    sidebar_prefs,
    working_site_api,
)
from auth_api import views as auth_views
from auth_api.api import (
    GroupViewSet,
    ObjectPermissionViewSet,
    UserViewSet,
    create_site_role,
    rbac_object_types,
    user_access_summary,
)
from auth_api.avatar_api import MyAvatar
from auth_api.ldap_api import (
    LDAPGroupMappingViewSet,
    TenantLDAPGroupMappingViewSet,
    ldap_groups,
    ldap_settings,
    ldap_test,
    ldap_test_login,
    tenant_ldap_groups,
    tenant_ldap_settings,
    tenant_ldap_test,
    tenant_ldap_test_login,
)
from auth_api.login_api import (
    login_api,
    logout_api,
    mfa_resend_api,
    mfa_verify_api,
    set_password_api,
    totp_confirm_api,
    totp_disable_api,
    totp_setup_api,
)
from auth_api.password_api import (
    password_change_api,
    password_reset_confirm_api,
    password_reset_request_api,
)
from auth_api.people_api import (
    PeopleGroupDetail,
    PeopleGroupList,
    PeopleList,
    PersonDetail,
)
from auth_api.people_pages import person_access, person_page
from auth_api.site_access import site_access
from auth_api.site_access_directory import (
    site_access_directory,
    site_access_directory_mapping,
)
from auth_api.sso_admin import IdentityProviderViewSet, SsoGroupMappingViewSet
from auth_api.sso_api import (
    sso_acs,
    sso_callback,
    sso_login,
    sso_metadata,
    sso_providers,
    sso_saml_finish,
)
from auth_api.token_api import ApiTokenViewSet
from auth_api.working_hours import my_working_hours
from compliance.api import (
    ComplianceRuleViewSet,
    compliance_config_marks,
    compliance_device_status,
    compliance_object_status,
    compliance_evaluate,
    compliance_fields,
    compliance_installed,
    compliance_object_types,
    compliance_pack,
    compliance_packs,
    compliance_run,
    compliance_summary,
    compliance_triage,
)
from compliance.eol_api import (
    eol_import,
    eol_platform_mapping,
    eol_product,
    eol_products,
    eol_refresh,
    eol_settings,
)
from compliance.eol_custom import EolCustomProductViewSet
from compliance.places_api import compliance_places
from compliance.tag_rules_api import TagRuleViewSet
from core import (
    deployment,
    server_protection,
    service_api,
    site_tls_api,
    upgrade,
    whats_new_api,
)
from core import notifications_api as core_notifications
from core import setup as core_setup
from core import (
    site_settings as site_settings_mod,
)
from core import (
    tenant_settings as tenant_settings_mod,
)
from core.bookmarks import BookmarkFolderViewSet, BookmarkViewSet
from core.dashboards import DashboardViewSet
from core.saved_filters import SavedFilterViewSet
from customization.api_views import customization_meta, object_labels
from integrations.api import (
    AutomationTargetViewSet,
    DeployRunViewSet,
    DeviceConfigSnapshotViewSet,
    DeviceConfigStateViewSet,
    WebhookViewSet,
)
from integrations.catalyst_api import (
    CatalystChangeViewSet,
    CatalystConnectionViewSet,
    CatalystLinkViewSet,
)
from integrations.connection_state import integration_connections
from integrations.connections_api import (
    VirtualizationSourceViewSet,
    WindowsServerConnectionViewSet,
    integration_settings,
    integrations_enabled,
)
from integrations.dhcp_api import (
    DhcpLeaseViewSet,
    DhcpReservationViewSet,
    DhcpScopeViewSet,
)
from integrations.dns_api import (
    DnsDriftViewSet,
    DnsRecordViewSet,
    DnsZoneViewSet,
)
from integrations.netbox_api import (
    netbox_import_detail,
    netbox_imports,
    netbox_test,
)
from integrations.pipelines_api import DeployPipelineRunViewSet, DeployPipelineViewSet
from integrations.script_targets import DeployResultView
from integrations.servicenow_api import ServiceNowConnectionViewSet
from integrations.servicenow_import_api import ServiceNowChangeViewSet, ServiceNowLinkViewSet
from integrations.stored_configs import (
    DeviceConfigVersionDiffView,
    DeviceConfigVersionsView,
    DeviceConfigVersionView,
)
from integrations.virt_api import (
    VirtChangeViewSet,
    VirtNetworkViewSet,
    VirtPlacementRuleViewSet,
    provider_facts,
)
from monitoring import my_logins_api as my_logins
from monitoring.terminal_list import EndTerminal, OpenTerminals
from routing.topology import bgp_topology_view
from routing.viewsets import (
    ASPathListRuleViewSet,
    ASPathListViewSet,
    BFDProfileViewSet,
    BGPAddressFamilyViewSet,
    BGPInstanceViewSet,
    BGPNeighborAFViewSet,
    BGPPeerGroupViewSet,
    BGPSessionViewSet,
    CommunityListRuleViewSet,
    CommunityListViewSet,
    CommunityViewSet,
    EIGRPInstanceViewSet,
    EIGRPInterfaceViewSet,
    EthernetSegmentMemberViewSet,
    EthernetSegmentViewSet,
    ISISInstanceViewSet,
    ISISInterfaceViewSet,
    LDPInstanceViewSet,
    OSPFAreaViewSet,
    OSPFInstanceViewSet,
    OSPFInterfaceViewSet,
    PolicyRuleViewSet,
    PrefixListRuleViewSet,
    PrefixListViewSet,
    RedistributionViewSet,
    ROAViewSet,
    RoutingKeychainViewSet,
    RoutingPolicyRuleViewSet,
    RoutingPolicyViewSet,
    RPKICacheViewSet,
    StaticRouteViewSet,
    VTEPMembershipViewSet,
    VTEPViewSet,
)
from vulnerabilities import browser_api as vuln_browser
from vulnerabilities.api import (
    vulnerability_import,
    vulnerability_settings,
    vulnerability_sync_run,
)
from vulnerabilities.fetch_api import vulnerability_cpe_search, vulnerability_refresh

from .accessory_type_views import AccessoryTypeViewSet
from .application_flows_api import ApplicationFlowViewSet
from .application_groups_api import ApplicationGroupAssignmentViewSet, ApplicationGroupViewSet
from .applications_api import ApplicationViewSet, InstalledSoftwareViewSet
from .cable_way_views import CableWayViewSet
from .csp_views import csp_report
from .dashboard_views import dashboard_view
from .dcim_choices import dcim_choices_view
from .dependency_maps import topology_dependencies_view
from .dependency_views import DependencyMediumViewSet, DeviceDependencyViewSet
from .editable_fields import editable_fields_view
from .flow_requirements_api import ApplicationFlowRequirementViewSet
from .inventory_list import InventoryViewSet
from .inventory_views import ansible_inventory
from .io_systems_api import IoDeviceViewSet, IoSystemViewSet
from .io_views import (
    io_export_view,
    io_fields_view,
    io_import_view,
    io_types_view,
)
from .led_state_api import device_leds_view
from .lifecycle_list import LifecycleViewSet
from .list_fields import list_fields_view
from .mac_bulk import mac_bulk_remove_view, mac_object_bulk_delete_view
from .mac_views import MacListViewSet, mac_detail_view
from .model_pack_views import ModelPackViewSet
from .oui_views import OuiRangeViewSet, oui_import, oui_import_run, oui_status
from .panel_layouts_api import PanelLayoutViewSet
from .platform_software_api import PlatformTargetViewSet, PlatformVersionViewSet
from .platforms_api import PlatformViewSet
from .port_part_views import PortPartViewSet
from .port_utilization_list import PortUtilizationViewSet
from .presence_views import (
    presence_heartbeat,
    presence_leave,
    presence_list,
)
from .rack_kit_views import RackKitViewSet
from .cable_manager_views import CableManagerViewSet
from .rack_pathway_views import RackPathwayViewSet
from .reports.kinds.inventory import inventory_report_file_view, inventory_report_view
from .reports.kinds.topology import (
    topology_report_file_view,
    topology_report_job_file_view,
    topology_report_job_view,
    topology_report_view,
)
from .sbom import sbom
from .schema_view import CachedSpectacularAPIView
from .search_views import search as search_view
from .site_map_outlines import SiteMapOutlineViewSet
from .site_map_views import site_map, site_map_cables, site_map_connections
from .software_versions_api import software_versions_summary
from .support_coverage_api import SupportContractViewSet, SupportCoverageViewSet
from .terraform_views import vm_render_view
from .topology_export import topology_pdf_file_view, topology_pdf_view
from .topology_views import (
    topology_logical_view,
    topology_summary_view,
    topology_view,
)
from .viewsets import (
    AggregateViewSet,
    AntennaTemplateViewSet,
    AntennaViewSet,
    AreaTypeViewSet,
    BuildingMaterialViewSet,
    ASNViewSet,
    AuxPortTemplateViewSet,
    AuxPortViewSet,
    CabinetRoleViewSet,
    CabinetTypeViewSet,
    CableTypeViewSet,
    TrayTypeViewSet,
    CabinetViewSet,
    CableRouteViewSet,
    CableViewSet,
    CircuitTerminationViewSet,
    CircuitTypeViewSet,
    CircuitViewSet,
    ClusterGroupViewSet,
    ClusterTypeViewSet,
    ClusterViewSet,
    ConfigBundleViewSet,
    ConfigContextViewSet,
    ConsolePortTemplateViewSet,
    ConsolePortViewSet,
    ConsoleServerPortTemplateViewSet,
    ConsoleServerPortViewSet,
    ContactAssignmentViewSet,
    ContactGroupViewSet,
    ContactRoleViewSet,
    ContactViewSet,
    CoolingFeedViewSet,
    CoolingIntakeTemplateViewSet,
    CoolingIntakeViewSet,
    CoolingOutflowTemplateViewSet,
    CoolingOutflowViewSet,
    CoolingSourceViewSet,
    CustomFieldGroupViewSet,
    CustomFieldViewSet,
    DeviceBayTemplateViewSet,
    DeviceBayViewSet,
    DeviceRoleViewSet,
    DeviceTypeServiceViewSet,
    DeviceTypeViewSet,
    DeviceViewSet,
    DocumentCategoryViewSet,
    DocumentViewSet,
    ExportTemplateViewSet,
    FHRPGroupAssignmentViewSet,
    FHRPGroupViewSet,
    FiberSettingsViewSet,
    FloorPlanAreaViewSet,
    FloorPlanLabelViewSet,
    FloorPlanRaisedFloorAreaViewSet,
    FloorPlanStackViewSet,
    FloorPlanTileViewSet,
    FloorPlanTrayViewSet,
    TrayLaneSetViewSet,
    FloorPlanViewSet,
    FloorPlanWallViewSet,
    FloorTileTypeViewSet,
    FrontPortTemplateViewSet,
    FrontPortViewSet,
    InterfaceTemplateViewSet,
    InterfaceViewSet,
    InventoryItemTemplateViewSet,
    InventoryItemViewSet,
    IPAddressViewSet,
    IPRangeViewSet,
    IPRoleViewSet,
    IPSecProfileViewSet,
    L2VPNTerminationViewSet,
    L2VPNViewSet,
    LabelTemplateViewSet,
    LocationTypeViewSet,
    LocationViewSet,
    MACAddressViewSet,
    ManufacturerViewSet,
    ModuleBayTemplateViewSet,
    ModuleBayViewSet,
    ModuleFrontPortTemplateViewSet,
    ModuleInterfaceTemplateViewSet,
    ModulePowerPortTemplateViewSet,
    ModuleRearPortTemplateViewSet,
    ModuleTypeViewSet,
    ModuleViewSet,
    NATRuleViewSet,
    PlatformGroupViewSet,
    PortReservationViewSet,
    PowerFeedViewSet,
    PowerOutletTemplateViewSet,
    PowerOutletViewSet,
    PowerPanelViewSet,
    PowerPortTemplateViewSet,
    PowerPortViewSet,
    PrefixRoleViewSet,
    PrefixViewSet,
    ProviderNetworkViewSet,
    ProviderViewSet,
    RackRoleViewSet,
    RackTypeAccessoryViewSet,
    RackTypeViewSet,
    RackViewSet,
    RearPortTemplateViewSet,
    RearPortViewSet,
    RegionViewSet,
    RIRViewSet,
    RoomViewSet,
    RouteTargetViewSet,
    SensitivityLabelViewSet,
    ServiceTemplateViewSet,
    ServiceViewSet,
    SiteMarkerViewSet,
    SiteViewSet,
    StationViewSet,
    StatusViewSet,
    TagViewSet,
    TenantGroupViewSet,
    TenantViewSet,
    TopologyViewViewSet,
    TunnelGroupViewSet,
    TunnelTerminationViewSet,
    TunnelViewSet,
    VirtualChassisViewSet,
    VirtualDiskViewSet,
    VirtualMachineGroupViewSet,
    VirtualMachineViewSet,
    VirtualSwitchViewSet,
    VLANGroupViewSet,
    VLANViewSet,
    VMInterfaceViewSet,
    VRFViewSet,
    WirelessLANGroupViewSet,
    WirelessLANViewSet,
    ZoneViewSet,
    resolve_shortlink,
)

router = DefaultRouter()
router.register(r"tenants",       TenantViewSet,      basename="tenant")
router.register(r"tenant-groups", TenantGroupViewSet, basename="tenant-group")
router.register(r"prefixes",      PrefixViewSet,      basename="prefix")
router.register(r"ips",           IPAddressViewSet,   basename="ip")
router.register(r"ip-ranges",     IPRangeViewSet,     basename="ip-range")
router.register(r"rirs",          RIRViewSet,         basename="rir")
router.register(r"aggregates",    AggregateViewSet,   basename="aggregate")
router.register(r"asns",          ASNViewSet,         basename="asn")
router.register(r"vrfs",          VRFViewSet,         basename="vrf")
router.register(r"route-targets", RouteTargetViewSet, basename="route-target")
router.register(r"sites",         SiteViewSet,        basename="site")
router.register(r"regions",       RegionViewSet,      basename="region")
router.register(r"locations",     LocationViewSet,    basename="location")
router.register(r"location-types", LocationTypeViewSet, basename="location-type")
router.register(r"area-types",    AreaTypeViewSet,    basename="area-type")
router.register(r"building-materials", BuildingMaterialViewSet, basename="building-material")
router.register(r"sensitivity-labels", SensitivityLabelViewSet, basename="sensitivity-label")
router.register(r"rooms",         RoomViewSet,        basename="room")
router.register(r"config-contexts", ConfigContextViewSet, basename="config-context")
router.register(r"export-templates", ExportTemplateViewSet, basename="export-template")
router.register(r"config-bundles", ConfigBundleViewSet, basename="config-bundle")
router.register(r"label-templates", LabelTemplateViewSet, basename="label-template")
router.register(r"documents",     DocumentViewSet,    basename="document")
router.register(r"document-categories", DocumentCategoryViewSet, basename="document-category")
router.register(r"vlans",         VLANViewSet,        basename="vlan")
router.register(r"mac-addresses",  MACAddressViewSet,  basename="mac-address")
router.register(r"oui-ranges",     OuiRangeViewSet,    basename="oui-range")
router.register(r"vlan-groups",   VLANGroupViewSet,   basename="vlan-group")
router.register(r"fhrp-groups",   FHRPGroupViewSet,   basename="fhrp-group")
router.register(r"fhrp-assignments", FHRPGroupAssignmentViewSet, basename="fhrp-assignment")
router.register(r"contacts",      ContactViewSet,     basename="contact")
router.register(r"contact-groups", ContactGroupViewSet, basename="contact-group")
router.register(r"contact-roles", ContactRoleViewSet,  basename="contact-role")
router.register(r"contact-assignments", ContactAssignmentViewSet, basename="contact-assignment")
router.register(r"providers",     ProviderViewSet,    basename="provider")
router.register(r"provider-networks", ProviderNetworkViewSet, basename="provider-network")
router.register(r"circuit-types", CircuitTypeViewSet, basename="circuit-type")
router.register(r"circuits",      CircuitViewSet,     basename="circuit")
router.register(r"circuit-terminations", CircuitTerminationViewSet, basename="circuit-termination")
router.register(r"support-contracts", SupportContractViewSet, basename="support-contract")
router.register(r"support-coverage", SupportCoverageViewSet, basename="support-coverage")
router.register(r"tunnel-terminations", TunnelTerminationViewSet, basename="tunnel-termination")
router.register(r"l2vpns",        L2VPNViewSet,       basename="l2vpn")
router.register(r"l2vpn-terminations", L2VPNTerminationViewSet, basename="l2vpn-termination")
router.register(r"virtual-chassis", VirtualChassisViewSet, basename="virtual-chassis")
router.register(r"stations", StationViewSet, basename="station")
router.register(r"io-systems", IoSystemViewSet, basename="io-system")
router.register(r"io-devices", IoDeviceViewSet, basename="io-device")
router.register(r"power-panels",  PowerPanelViewSet,  basename="power-panel")
router.register(r"power-feeds",   PowerFeedViewSet,   basename="power-feed")
router.register(r"cooling-sources", CoolingSourceViewSet, basename="cooling-source")
router.register(r"cooling-feeds", CoolingFeedViewSet, basename="cooling-feed")
router.register(r"wireless-lan-groups", WirelessLANGroupViewSet, basename="wireless-lan-group")
router.register(r"wireless-lans", WirelessLANViewSet, basename="wireless-lan")
router.register(r"tunnel-groups", TunnelGroupViewSet, basename="tunnel-group")
router.register(r"ipsec-profiles", IPSecProfileViewSet, basename="ipsec-profile")
router.register(r"tunnels",       TunnelViewSet,      basename="tunnel")
router.register(r"tags",          TagViewSet,         basename="tag")
router.register(r"site-markers",  SiteMarkerViewSet, basename="site-marker")
router.register(r"site-map-outlines", SiteMapOutlineViewSet, basename="site-map-outline")
router.register(r"statuses",      StatusViewSet,    basename="status")
# Legacy alias - the page/API were renamed "statuses" (they cover every model,
# not just IPs); old integrations keep working.
router.register(r"ip-statuses",   StatusViewSet,    basename="ip-status")
router.register(r"ip-roles",      IPRoleViewSet,      basename="ip-role")
router.register(r"prefix-roles",  PrefixRoleViewSet,  basename="prefix-role")
router.register(r"zones",         ZoneViewSet,        basename="zone")
router.register(r"manufacturers", ManufacturerViewSet, basename="manufacturer")
router.register(r"cluster-types", ClusterTypeViewSet, basename="cluster-type")
router.register(r"cluster-groups", ClusterGroupViewSet, basename="cluster-group")
router.register(r"clusters",      ClusterViewSet,     basename="cluster")
router.register(r"virtual-machines", VirtualMachineViewSet, basename="virtual-machine")
router.register(r"vm-groups", VirtualMachineGroupViewSet, basename="vm-group")
router.register(r"virtual-switches", VirtualSwitchViewSet, basename="virtual-switch")
router.register(r"vm-interfaces",  VMInterfaceViewSet, basename="vm-interface")
router.register(r"virtual-disks",  VirtualDiskViewSet, basename="virtual-disk")
router.register(r"racks",         RackViewSet,        basename="rack")
router.register(r"rack-roles",    RackRoleViewSet,    basename="rack-role")
router.register(r"rack-types",    RackTypeViewSet,    basename="rack-type")
router.register(r"rack-type-accessories", RackTypeAccessoryViewSet,
                basename="rack-type-accessory")
router.register(r"cabinets",      CabinetViewSet,     basename="cabinet")
router.register(r"cabinet-roles", CabinetRoleViewSet, basename="cabinet-role")
router.register(r"cable-types",   CableTypeViewSet,   basename="cable-type")
router.register(r"tray-types",    TrayTypeViewSet,    basename="tray-type")
router.register(r"cabinet-types", CabinetTypeViewSet, basename="cabinet-type")
router.register(r"device-roles",  DeviceRoleViewSet,  basename="device-role")
router.register(r"platform-groups", PlatformGroupViewSet, basename="platform-group")
router.register(r"platforms",     PlatformViewSet,    basename="platform")
router.register(r"platform-versions", PlatformVersionViewSet, basename="platform-version")
router.register(r"platform-targets", PlatformTargetViewSet, basename="platform-target")
router.register(r"applications", ApplicationViewSet, basename="application")
router.register(r"installed-software", InstalledSoftwareViewSet, basename="installed-software")
router.register(r"application-groups", ApplicationGroupViewSet, basename="application-group")
router.register(r"application-group-assignments", ApplicationGroupAssignmentViewSet,
                basename="application-group-assignment")
router.register(r"application-flows", ApplicationFlowViewSet, basename="application-flow")
router.register(r"application-flow-requirements", ApplicationFlowRequirementViewSet,
                basename="application-flow-requirement")
router.register(r"nat-rules",     NATRuleViewSet,     basename="natrule")
# Routing - on this router (not a mounted app router) so bulk edit, planned
# changes, CSV IO and the assistant's router walk all see the types.
router.register(r"routing/prefix-lists", PrefixListViewSet, basename="prefixlist")
router.register(r"routing/prefix-list-rules", PrefixListRuleViewSet,
                basename="prefixlistrule")
router.register(r"routing/communities", CommunityViewSet, basename="community")
router.register(r"routing/community-lists", CommunityListViewSet,
                basename="communitylist")
router.register(r"routing/community-list-rules", CommunityListRuleViewSet,
                basename="communitylistrule")
router.register(r"routing/as-path-lists", ASPathListViewSet, basename="aspathlist")
router.register(r"routing/as-path-list-rules", ASPathListRuleViewSet,
                basename="aspathlistrule")
router.register(r"routing/policies", RoutingPolicyViewSet, basename="routingpolicy")
router.register(r"routing/policy-rules", RoutingPolicyRuleViewSet,
                basename="routingpolicyrule")
router.register(r"routing/keychains", RoutingKeychainViewSet,
                basename="routingkeychain")
router.register(r"routing/bfd-profiles", BFDProfileViewSet, basename="bfdprofile")
router.register(r"routing/rpki-caches", RPKICacheViewSet, basename="rpkicache")
router.register(r"routing/roas", ROAViewSet, basename="roa")
router.register(r"routing/static-routes", StaticRouteViewSet, basename="staticroute")
# `ip rule` rows; `routing/policy-rules` is the route-map rule endpoint.
router.register(r"routing/ip-rules", PolicyRuleViewSet, basename="policyrule")
router.register(r"routing/bgp-instances", BGPInstanceViewSet, basename="bgpinstance")
router.register(r"routing/bgp-address-families", BGPAddressFamilyViewSet,
                basename="bgpaddressfamily")
router.register(r"routing/redistributions", RedistributionViewSet,
                basename="redistribution")
router.register(r"routing/bgp-peer-groups", BGPPeerGroupViewSet, basename="bgppeergroup")
router.register(r"routing/bgp-sessions", BGPSessionViewSet, basename="bgpsession")
router.register(r"routing/bgp-neighbor-afs", BGPNeighborAFViewSet, basename="bgpneighboraf")
router.register(r"routing/ospf-areas", OSPFAreaViewSet, basename="ospfarea")
router.register(r"routing/ospf-instances", OSPFInstanceViewSet, basename="ospfinstance")
router.register(r"routing/ospf-interfaces", OSPFInterfaceViewSet, basename="ospfinterface")
router.register(r"routing/isis-instances", ISISInstanceViewSet, basename="isisinstance")
router.register(r"routing/isis-interfaces", ISISInterfaceViewSet, basename="isisinterface")
router.register(r"routing/eigrp-instances", EIGRPInstanceViewSet, basename="eigrpinstance")
router.register(r"routing/eigrp-interfaces", EIGRPInterfaceViewSet, basename="eigrpinterface")
router.register(r"routing/vteps", VTEPViewSet, basename="vtep")
router.register(r"routing/ethernet-segments", EthernetSegmentViewSet, basename="ethernetsegment")
router.register(r"routing/ethernet-segment-members", EthernetSegmentMemberViewSet,
                basename="ethernetsegmentmember")
router.register(r"routing/ldp-instances", LDPInstanceViewSet, basename="ldpinstance")
router.register(r"routing/vtep-memberships", VTEPMembershipViewSet, basename="vtepmembership")
router.register(r"services",      ServiceViewSet,     basename="service")
router.register(r"service-templates", ServiceTemplateViewSet, basename="service-template")
router.register(r"device-types",  DeviceTypeViewSet,  basename="device-type")
router.register(r"devices",       DeviceViewSet,      basename="device")
router.register(r"interfaces",    InterfaceViewSet,   basename="interface")
router.register(r"rear-ports",    RearPortViewSet,    basename="rear-port")
router.register(r"front-ports",   FrontPortViewSet,   basename="front-port")
router.register(r"console-ports", ConsolePortViewSet, basename="console-port")
router.register(r"console-server-ports", ConsoleServerPortViewSet, basename="console-server-port")
router.register(r"power-ports",   PowerPortViewSet,   basename="power-port")
router.register(r"power-outlets", PowerOutletViewSet, basename="power-outlet")
router.register(r"cooling-intakes", CoolingIntakeViewSet, basename="cooling-intake")
router.register(r"cooling-outflows", CoolingOutflowViewSet, basename="cooling-outflow")
router.register(r"aux-ports",     AuxPortViewSet,     basename="aux-port")
router.register(r"antennas", AntennaViewSet, basename="antenna")
router.register(r"interface-templates", InterfaceTemplateViewSet, basename="interface-template")
router.register(r"device-type-services", DeviceTypeServiceViewSet, basename="device-type-service")
router.register(r"console-port-templates", ConsolePortTemplateViewSet, basename="console-port-template")
router.register(r"console-server-port-templates", ConsoleServerPortTemplateViewSet, basename="console-server-port-template")
router.register(r"power-port-templates", PowerPortTemplateViewSet, basename="power-port-template")
router.register(r"power-outlet-templates", PowerOutletTemplateViewSet, basename="power-outlet-template")
router.register(r"cooling-intake-templates", CoolingIntakeTemplateViewSet, basename="cooling-intake-template")
router.register(r"cooling-outflow-templates", CoolingOutflowTemplateViewSet, basename="cooling-outflow-template")
router.register(r"rear-port-templates", RearPortTemplateViewSet, basename="rear-port-template")
router.register(r"front-port-templates", FrontPortTemplateViewSet, basename="front-port-template")
router.register(r"aux-port-templates", AuxPortTemplateViewSet, basename="aux-port-template")
router.register(r"antenna-templates", AntennaTemplateViewSet, basename="antenna-template")
router.register(r"device-bay-templates", DeviceBayTemplateViewSet, basename="device-bay-template")
router.register(r"inventory-item-templates", InventoryItemTemplateViewSet, basename="inventory-item-template")
router.register(r"inventory-items", InventoryItemViewSet, basename="inventory-item")
router.register(r"device-bays", DeviceBayViewSet, basename="device-bay")
router.register(r"module-bay-templates", ModuleBayTemplateViewSet, basename="module-bay-template")
router.register(r"module-bays", ModuleBayViewSet, basename="module-bay")
router.register(r"module-types", ModuleTypeViewSet, basename="module-type")
router.register(r"model-packs", ModelPackViewSet, basename="model-pack")
router.register(r"accessory-types", AccessoryTypeViewSet, basename="accessory-type")
router.register(r"port-parts", PortPartViewSet, basename="port-part")
router.register(r"rack-kits", RackKitViewSet, basename="rack-kit")
router.register(r"cable-managers", CableManagerViewSet, basename="cable-manager")
router.register(r"rack-pathways", RackPathwayViewSet, basename="rack-pathway")
router.register(r"cable-ways", CableWayViewSet, basename="cable-way")
router.register(r"topology-views", TopologyViewViewSet, basename="topology-view")
router.register(r"floor-tile-types", FloorTileTypeViewSet, basename="floor-tile-type")
router.register(r"floor-plans", FloorPlanViewSet, basename="floor-plan")
router.register(r"floor-plan-stacks", FloorPlanStackViewSet, basename="floor-plan-stack")
# The floor plan detail panels' layouts (tenant admins; api.panel_layouts).
router.register(r"panel-layouts", PanelLayoutViewSet, basename="panel-layout")
router.register(r"floor-plan-tiles", FloorPlanTileViewSet, basename="floor-plan-tile")
router.register(r"floor-plan-trays", FloorPlanTrayViewSet, basename="floor-plan-tray")
router.register(r"tray-lane-sets", TrayLaneSetViewSet, basename="tray-lane-set")
router.register(
    r"floor-plan-raised-floors",
    FloorPlanRaisedFloorAreaViewSet,
    basename="floor-plan-raised-floor",
)
router.register(
    r"floor-plan-walls", FloorPlanWallViewSet, basename="floor-plan-wall"
)
router.register(
    r"floor-plan-areas", FloorPlanAreaViewSet, basename="floor-plan-area"
)
router.register(
    r"floor-plan-labels", FloorPlanLabelViewSet, basename="floor-plan-label"
)
router.register(r"cable-routes", CableRouteViewSet, basename="cable-route")
router.register(r"module-interface-templates", ModuleInterfaceTemplateViewSet, basename="module-interface-template")
router.register(r"module-power-port-templates", ModulePowerPortTemplateViewSet, basename="module-power-port-template")
router.register(r"module-rear-port-templates", ModuleRearPortTemplateViewSet, basename="module-rear-port-template")
router.register(r"module-front-port-templates", ModuleFrontPortTemplateViewSet, basename="module-front-port-template")
router.register(r"modules", ModuleViewSet, basename="module")
router.register(r"cables",        CableViewSet,       basename="cable")
# Device dependencies and their media catalog (#450).
router.register(r"device-dependencies", DeviceDependencyViewSet,
                basename="device-dependency")
router.register(r"dependency-media", DependencyMediumViewSet, basename="dependency-medium")
router.register(r"port-reservations", PortReservationViewSet, basename="port-reservation")
router.register(r"fiber-settings", FiberSettingsViewSet, basename="fiber-settings")
router.register(r"custom-fields", CustomFieldViewSet, basename="custom-field")
router.register(r"custom-field-groups", CustomFieldGroupViewSet, basename="custom-field-group")
router.register(r"changelog",     ChangeLogViewSet,   basename="changelog")
router.register(r"bookmarks",     BookmarkViewSet,    basename="bookmark")
router.register(r"bookmark-folders", BookmarkFolderViewSet, basename="bookmark-folder")
router.register(r"saved-filters", SavedFilterViewSet, basename="saved-filter")
router.register(r"dashboards", DashboardViewSet, basename="dashboard")
router.register(r"api-tokens",    ApiTokenViewSet,    basename="api-token")
router.register(r"webhooks",      WebhookViewSet,     basename="webhook")
router.register(r"automation-targets", AutomationTargetViewSet, basename="automation-target")
router.register(r"windows-connections", WindowsServerConnectionViewSet,
                basename="windows-connection")
router.register(r"servicenow-connections", ServiceNowConnectionViewSet,
                basename="servicenow-connection")
router.register(r"servicenow-changes", ServiceNowChangeViewSet, basename="servicenow-change")
router.register(r"servicenow-links", ServiceNowLinkViewSet, basename="servicenow-link")
router.register(r"catalyst-connections", CatalystConnectionViewSet,
                basename="catalyst-connection")
router.register(r"catalyst-changes", CatalystChangeViewSet, basename="catalyst-change")
router.register(r"catalyst-links", CatalystLinkViewSet, basename="catalyst-link")
router.register(r"virtualization-sources", VirtualizationSourceViewSet,
                basename="virtualization-source")
router.register(r"dhcp-scopes", DhcpScopeViewSet, basename="dhcp-scope")
router.register(r"dhcp-reservations", DhcpReservationViewSet,
                basename="dhcp-reservation")
router.register(r"dhcp-leases", DhcpLeaseViewSet, basename="dhcp-lease")
router.register(r"dns-zones", DnsZoneViewSet, basename="dns-zone")
router.register(r"dns-drifts", DnsDriftViewSet, basename="dns-drift")
router.register(r"dns-records", DnsRecordViewSet, basename="dns-record")
router.register(r"virt-changes", VirtChangeViewSet, basename="virt-change")
router.register(r"virt-networks", VirtNetworkViewSet, basename="virt-network")
router.register(r"virt-placement-rules", VirtPlacementRuleViewSet,
                basename="virt-placement-rule")
router.register(r"deploy-runs",   DeployRunViewSet,   basename="deploy-run")
router.register(r"deploy-pipelines", DeployPipelineViewSet, basename="deploy-pipeline")
router.register(r"deploy-pipeline-runs", DeployPipelineRunViewSet,
                basename="deploy-pipeline-run")
router.register(r"config-states", DeviceConfigStateViewSet, basename="config-state")
router.register(r"config-snapshots", DeviceConfigSnapshotViewSet, basename="config-snapshot")
router.register(r"journal",       JournalEntryViewSet, basename="journal")
router.register(r"tag-rules", TagRuleViewSet, basename="tag-rule")
router.register(r"compliance-rules", ComplianceRuleViewSet, basename="compliance-rule")
router.register(r"eol/custom-products", EolCustomProductViewSet,
                basename="eol-custom-product")
router.register(r"users",         UserViewSet,        basename="user")
router.register(r"groups",        GroupViewSet,       basename="group")
router.register(r"object-permissions", ObjectPermissionViewSet, basename="object-permission")
router.register(r"ldap-group-mappings", LDAPGroupMappingViewSet, basename="ldap-group-mapping")
router.register(r"identity-providers", IdentityProviderViewSet, basename="identity-provider")
router.register(r"sso-group-mappings", SsoGroupMappingViewSet, basename="sso-group-mapping")
router.register(r"tenant-ldap-group-mappings", TenantLDAPGroupMappingViewSet, basename="tenant-ldap-group-mapping")

urlpatterns = [
    # OpenAPI schema + interactive reference. /api/ lands on the docs so hitting
    # the API root gives the object-grouped reference, not the raw router index.
    # Generating the schema walks every viewset; the view caches one copy
    # per release, after the permission check (schema_view.py).
    path("schema/", CachedSpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    path("docs/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    path("", RedirectView.as_view(pattern_name="docs", permanent=False), name="api-root"),

    path("dashboard/", dashboard_view, name="dashboard"),
    path("site-map/", site_map, name="site-map"),
    path("site-map/connections/", site_map_connections, name="site-map-connections"),
    path("site-map/cables/", site_map_cables, name="site-map-cables"),
    path("resolve/", resolve_shortlink, name="resolve-shortlink"),
    path("presence/heartbeat/", presence_heartbeat, name="presence-heartbeat"),
    path("presence/leave/", presence_leave, name="presence-leave"),
    path("presence/", presence_list, name="presence-list"),
    path("compliance/evaluate/", compliance_evaluate, name="compliance-evaluate"),
    path("compliance/summary/", compliance_summary, name="compliance-summary"),
    path("compliance/triage/", compliance_triage, name="compliance-triage"),
    path("compliance/object-types/", compliance_object_types, name="compliance-object-types"),
    path("compliance/run/", compliance_run, name="compliance-run"),
    path("compliance/packs/", compliance_packs, name="compliance-packs"),
    path("compliance/packs/<slug:key>/", compliance_pack, name="compliance-pack"),
    path("compliance/places/", compliance_places, name="compliance-places"),
    path("compliance/fields/", compliance_fields, name="compliance-fields"),
    path("compliance/installed/", compliance_installed, name="compliance-installed"),
    path("compliance/devices/<uuid:device_id>/", compliance_device_status,
         name="compliance-device-status"),
    path("compliance/objects/<slug:object_type>/<uuid:pk>/config-marks/",
         compliance_config_marks, name="compliance-config-marks"),
    path("compliance/objects/<slug:object_type>/<uuid:pk>/", compliance_object_status,
         name="compliance-object-status"),
    path("eol/settings/", eol_settings, name="eol-settings"),
    path("eol/refresh/", eol_refresh, name="eol-refresh"),
    path("eol/import/", eol_import, name="eol-import"),
    path("eol/products/", eol_products, name="eol-products"),
    path("eol/products/<slug:source>/<str:name>/", eol_product, name="eol-product"),
    path("eol/platforms/<uuid:platform_id>/", eol_platform_mapping,
         name="eol-platform-mapping"),
    path("vulnerabilities/settings/", vulnerability_settings,
         name="vulnerability-settings"),
    path("vulnerabilities/import/", vulnerability_import, name="vulnerability-import"),
    path("vulnerabilities/sync/", vuln_browser.sync_start, name="vulnerability-sync"),
    path("vulnerabilities/sync/<uuid:run_id>/", vulnerability_sync_run,
         name="vulnerability-sync-run"),
    path("vulnerabilities/sync/<uuid:run_id>/nvd/", vuln_browser.sync_nvd,
         name="vulnerability-sync-nvd"),
    path("vulnerabilities/sync/<uuid:run_id>/epss-plan/", vuln_browser.sync_epss_plan,
         name="vulnerability-sync-epss-plan"),
    path("vulnerabilities/sync/<uuid:run_id>/epss/", vuln_browser.sync_epss,
         name="vulnerability-sync-epss"),
    path("vulnerabilities/sync/<uuid:run_id>/osv-ids/", vuln_browser.sync_osv_ids,
         name="vulnerability-sync-osv-ids"),
    path("vulnerabilities/sync/<uuid:run_id>/osv/", vuln_browser.sync_osv,
         name="vulnerability-sync-osv"),
    path("vulnerabilities/sync/<uuid:run_id>/finish/", vuln_browser.sync_finish,
         name="vulnerability-sync-finish"),
    path("vulnerabilities/refresh/", vulnerability_refresh, name="vulnerability-refresh"),
    path("vulnerabilities/cpe/search/", vulnerability_cpe_search,
         name="vulnerability-cpe-search"),
    path("rbac/object-types/", rbac_object_types, name="rbac-object-types"),
    path("rbac/site-role/", create_site_role, name="rbac-site-role"),
    path("rbac/site-access/", site_access, name="rbac-site-access"),
    path("rbac/site-access/directory/", site_access_directory,
         name="rbac-site-access-directory"),
    path("rbac/site-access/directory/<str:ref>/", site_access_directory_mapping,
         name="rbac-site-access-directory-mapping"),
    path("users/<int:user_id>/access-summary/", user_access_summary,
         name="user-access-summary"),
    # Tenant members for pickers outside user administration. The literal
    # "groups/" routes come before "<int:pk>/".
    path("people/", PeopleList.as_view(), name="people-list"),
    path("people/groups/", PeopleGroupList.as_view(), name="people-group-list"),
    path("people/groups/<int:pk>/", PeopleGroupDetail.as_view(),
         name="people-group-detail"),
    # A person's own page (auth_api.people_pages); <who> is an id or @username.
    path("people/<str:who>/page/", person_page, name="person-page"),
    path("people/<str:who>/access/", person_access, name="person-access"),
    path("me/working-hours/", my_working_hours, name="me-working-hours"),
    # Logins of one's own for the SSH terminal (monitoring.personal_logins).
    path("me/logins/", my_logins.MyLogins.as_view(), name="me-logins"),
    path("me/logins/here/", my_logins.LoginsHere.as_view(), name="me-logins-here"),
    path("me/logins/<uuid:pk>/", my_logins.MyLogin.as_view(), name="me-login"),
    path("me/logins/<uuid:pk>/show/", my_logins.ShowMyLogin.as_view(), name="me-login-show"),
    path("personal-logins/locks/preview/", my_logins.WouldLock.as_view(),
         name="personal-logins-would-lock"),
    # Open SSH terminals, for administrators (monitoring.terminal_list).
    path("terminal-sessions/", OpenTerminals.as_view(), name="terminal-sessions"),
    path("terminal-sessions/<str:ref>/end/", EndTerminal.as_view(),
         name="terminal-session-end"),
    path("monitoring/terminal-logins/", my_logins.TerminalLogins.as_view(),
         name="terminal-logins"),
    path("people/<str:who>/logins/", my_logins.PersonLogins.as_view(), name="person-logins"),
    path("people/<str:who>/logins/<uuid:pk>/", my_logins.PersonLogin.as_view(),
         name="person-login"),
    path("people/<int:pk>/", PersonDetail.as_view(), name="people-detail"),
    path("inventory/ansible/", ansible_inventory, name="inventory-ansible"),
    path("sbom/", sbom, name="sbom"),
    # The Lifecycle page (#436): end dates per device and VM, soonest first.
    # The Inventory page (docs/dcim/stock.md): items and installed modules.
    path("inventory/", InventoryViewSet.as_view({"get": "list"}), name="inventory-list"),
    path("inventory/facets/", InventoryViewSet.as_view({"get": "table_facets"}),
         name="inventory-facets"),
    path("inventory/table-ids/", InventoryViewSet.as_view({"get": "table_ids"}),
         name="inventory-table-ids"),
    path("inventory/counts/", InventoryViewSet.as_view({"get": "counts"}),
         name="inventory-counts"),
    path("inventory/report/", inventory_report_view, name="inventory-report"),
    path("inventory/report/<str:token>/", inventory_report_file_view,
         name="inventory-report-file"),
    # The Counts view's rail: the same rows, so the same facets.
    path("inventory/counts/facets/", InventoryViewSet.as_view({"get": "counts_facets"}),
         name="inventory-counts-facets"),
    path("lifecycle/", LifecycleViewSet.as_view({"get": "list"}), name="lifecycle-overview"),
    path("lifecycle/facets/", LifecycleViewSet.as_view({"get": "table_facets"}),
         name="lifecycle-facets"),
    path("lifecycle/table-ids/", LifecycleViewSet.as_view({"get": "table_ids"}),
         name="lifecycle-table-ids"),
    path("lifecycle/summary/", LifecycleViewSet.as_view({"get": "summary"}),
         name="lifecycle-summary"),
    path("lifecycle/versions/", software_versions_summary, name="lifecycle-versions"),
    path("virtual-machines/<uuid:pk>/render/", vm_render_view, name="vm-render"),
    # Generic round-trip export/import (any IO-capable object type).
    path("io/types/", io_types_view, name="io-types"),
    path("io/<slug:slug>/fields/", io_fields_view, name="io-fields"),
    path("io/<slug:slug>/export/", io_export_view, name="io-export"),
    path("io/<slug:slug>/import/", io_import_view, name="io-import"),
    # NetBox instance migration (tenant-admin; runs on the RQ low queue).
    path("integrations/settings/connections/", integration_connections,
         name="integration-connections"),
    path("integrations/settings/", integration_settings,
         name="integration-settings"),
    path("provider-facts/", provider_facts, name="provider-facts"),
    path("integrations/enabled/", integrations_enabled,
         name="integrations-enabled"),
    path("netbox-import/test/", netbox_test, name="netbox-import-test"),
    path("netbox-import/", netbox_imports, name="netbox-imports"),
    path("netbox-import/<uuid:run_id>/", netbox_import_detail,
         name="netbox-import-detail"),
    path("search/", search_view, name="search"),
    # CSP violation report sink (unauthenticated; the browser posts here per the
    # Content-Security-Policy report-uri set at the nginx edge).
    path("csp-report/", csp_report, name="csp-report"),
    # Status LED states for the 3D room, the viewers and LED overlays.
    path("device-leds/", device_leds_view, name="device-leds"),
    path("topology/", topology_view, name="topology"),
    path("routing/topology/bgp/", bgp_topology_view, name="routing-topology-bgp"),
    path("topology/logical/", topology_logical_view, name="topology-logical"),
    # The Dependencies layer (#450).
    path("topology/dependencies/", topology_dependencies_view,
         name="topology-dependencies"),
    path("topology/summary/", topology_summary_view, name="topology-summary"),
    # The Diagram as a PDF (WeasyPrint); ?print=1 answers with a short-lived link.
    path("topology/export/pdf/", topology_pdf_view, name="topology-export-pdf"),
    path("topology/export/pdf/<str:token>/", topology_pdf_file_view,
         name="topology-export-pdf-file"),
    # The topology report: the drawing above plus cover, chapters and tables.
    path("topology/report/", topology_report_view, name="topology-report"),
    path("topology/report/job/<str:token>/", topology_report_job_view,
         name="topology-report-job"),
    path("topology/report/job/<str:token>/file/", topology_report_job_file_view,
         name="topology-report-job-file"),
    path("topology/report/<str:token>/", topology_report_file_view,
         name="topology-report-file"),
    # Any diagram as a PDF, by kind (#163); the topology paths above are the
    # same views.
    path("diagram/export/pdf/", topology_pdf_view, name="diagram-export-pdf"),
    path("diagram/export/pdf/<str:token>/", topology_pdf_file_view,
         name="diagram-export-pdf-file"),
    path("customization/meta/", customization_meta, name="customization-meta"),
    path("customization/object-labels/", object_labels, name="customization-object-labels"),
    path("oui/status/", oui_status, name="oui-status"),
    path("oui/import/", oui_import, name="oui-import"),
    path("oui/import/<uuid:run_id>/", oui_import_run, name="oui-import-run"),
    path("port-utilization/", PortUtilizationViewSet.as_view({"get": "list"}),
         name="port-utilization"),
    path("port-utilization/facets/", PortUtilizationViewSet.as_view({"get": "table_facets"}),
         name="port-utilization-facets"),
    path("port-utilization/table-ids/", PortUtilizationViewSet.as_view({"get": "table_ids"}),
         name="port-utilization-table-ids"),
    path("macs/", MacListViewSet.as_view({"get": "list"}), name="macs"),
    path("macs/facets/", MacListViewSet.as_view({"get": "table_facets"}), name="macs-facets"),
    path("macs/table-ids/", MacListViewSet.as_view({"get": "table_ids"}), name="macs-table-ids"),
    path("macs/bulk-remove/", mac_bulk_remove_view, name="macs-bulk-remove"),
    # Ahead of the router so it wins over the mac-addresses detail route.
    path(
        "mac-addresses/bulk-delete/",
        mac_object_bulk_delete_view,
        name="mac-address-bulk-delete",
    ),
    path("macs/<str:mac>/", mac_detail_view, name="mac-detail"),
    path("dcim/choices/", dcim_choices_view, name="dcim-choices"),
    path("editable-fields/", editable_fields_view, name="editable-fields"),
    path("list-fields/", list_fields_view, name="list-fields"),
    path("monitoring/", include("monitoring.api_urls")),
    path("zabbix/", include("zabbix.api_urls")),
    path("oxidized/", include("oxidized.api_urls")),
    # Configs a person stores on a device (integrations.stored_configs).
    path("devices/<uuid:device_id>/stored-configs/", DeviceConfigVersionsView.as_view(),
         name="device-stored-configs"),
    path("devices/<uuid:device_id>/stored-configs/diff/",
         DeviceConfigVersionDiffView.as_view(), name="device-stored-config-diff"),
    path("devices/<uuid:device_id>/stored-configs/<uuid:version_id>/",
         DeviceConfigVersionView.as_view(), name="device-stored-config"),
    path("prtg/", include("prtg.api_urls")),
    # Device profiles: /api/device-profiles/ and /api/device-profile-assignments/.
    path("", include("profiles.api_urls")),
    # Vulnerability mappings, matches, policy and per-object lists (#451).
    path("", include("vulnerabilities.api_urls")),
    # Built-in discovery: profiles, runs, per-host packages (#451 B2).
    path("", include("discovery.api_urls")),
    path("planning/", include("planning.api_urls")),
    path("deliveries/", include("deliveries.urls")),
    # Who is on call (#245).
    path("oncall/", include("oncall.urls")),
    # What users report, and who is responsible for what.
    path("problems/", include("problems.urls")),
    path("", include("blueprints.api_urls")),
    path("", include("planning.change_set_urls")),
    path("outpost/", include("monitoring.outpost_urls")),
    # Background job queue admin (RQ introspection) - gated on jobs.manage.
    path("jobs/", include("jobs.api_urls")),
    # Imports and exports that run in the background, and their files.
    path("background-runs/", include("jobs.runs_urls")),
    path("backups/", include("backups.api_urls")),
    path("scripts/", include("scripting.api_urls")),
    path("agent/", include("agents.api_urls")),
    path("assistant/", include("assistant.api_urls")),
    path("mcp/", agent_mcp, name="mcp"),
    # Plugin framework: installed-plugin inventory + each plugin's own API.
    path("plugins/", include("plugins.api_urls")),
    # Host service control (restart units, apply plugins) - superuser only.
    # Lives under system/ because /api/services/ is the SERVICE resource (a
    # network service on a device or VM). These paths are declared before the
    # router, so while they sat on "services/" they shadowed its list route and
    # POST /api/services/ answered 405 - services could not be created at all.
    path("system/services/", service_api.services_list, name="services-list"),
    path("system/services/workers/", service_api.set_workers,
         name="services-workers"),
    path("system/server-protection/", server_protection.server_protection, name="server-protection"),
    path("system/site-certificate/", site_tls_api.site_certificate, name="site-certificate"),
    path("system/site-certificate/upload/", site_tls_api.site_certificate_upload,
         name="site-certificate-upload"),
    path("system/site-certificate/self-signed/", site_tls_api.site_certificate_self_signed,
         name="site-certificate-self-signed"),
    path("system/site-certificate/acme/", site_tls_api.site_certificate_acme,
         name="site-certificate-acme"),
    path("system/site-certificate/watch/", site_tls_api.site_certificate_watch,
         name="site-certificate-watch"),
    path("system/services/restart-all/", service_api.restart_danbyte,
         name="services-restart-all"),
    path("system/services/<str:key>/restart/", service_api.service_restart,
         name="service-restart"),
    # Identity + per-table column preferences for the React frontend. The
    # auth_api HTML urlconf isn't mounted (archived), so these JSON views are
    # surfaced here under /api/ where the SPA can reach them.
    path("me/", auth_views.me_json, name="me"),
    # The site the lists are narrowed to (a filter, never a permission).
    path("working-site/", working_site_api.working_site_view, name="working-site"),
    path("working-site/object/", working_site_api.object_site_view,
         name="working-site-object"),
    path("timezones/", auth_views.timezones_json, name="timezones"),
    path("me/prefs/", auth_views.me_prefs, name="me-prefs"),
    path("me/avatar/", MyAvatar.as_view(), name="me-avatar"),
    path("notifications/", core_notifications.notifications, name="notifications"),
    path("notifications/read/", core_notifications.notifications_read,
         name="notifications-read"),
    # Session login + MFA for the React SPA (two-step: password → code).
    path("auth/login/", login_api, name="auth-login"),
    path("auth/logout/", logout_api, name="auth-logout"),
    # Prove it's you before a stored secret is shown (auth_api.prove).
    path("auth/prove/", prove.ProveView.as_view(), name="auth-prove"),
    path("auth/prove/sso/", prove.start_sso, name="auth-prove-sso"),
    # Single sign-on (OIDC): public provider list + login/callback per provider.
    path("auth/sso/providers/", sso_providers, name="sso-providers"),
    path("auth/sso/<slug:slug>/login/", sso_login, name="sso-login"),
    path("auth/sso/<slug:slug>/callback/", sso_callback, name="sso-callback"),
    path("auth/sso/<slug:slug>/acs/", sso_acs, name="sso-acs"),
    path("auth/sso/<slug:slug>/finish/", sso_saml_finish, name="sso-saml-finish"),
    path("auth/sso/<slug:slug>/metadata/", sso_metadata, name="sso-metadata"),
    path("auth/set-password/", set_password_api, name="auth-set-password"),
    # Self-service password change (session + CSRF) and reset by email (#492).
    path("auth/password/change/", password_change_api, name="auth-password-change"),
    path("auth/password-reset/", password_reset_request_api, name="auth-password-reset"),
    path("auth/password-reset/confirm/", password_reset_confirm_api,
         name="auth-password-reset-confirm"),
    path("auth/mfa/verify/", mfa_verify_api, name="auth-mfa-verify"),
    path("auth/mfa/resend/", mfa_resend_api, name="auth-mfa-resend"),
    path("auth/mfa/totp/setup/", totp_setup_api, name="auth-totp-setup"),
    path("auth/mfa/totp/confirm/", totp_confirm_api, name="auth-totp-confirm"),
    path("auth/mfa/totp/disable/", totp_disable_api, name="auth-totp-disable"),
    # Deployment-wide Email & Delivery settings (Admin / users.manage).
    path("deployment/email/", deployment.deployment_settings,
         name="deployment-email"),
    path("deployment/email/test/", deployment.deployment_test_email,
         name="deployment-email-test"),
    # Preview the redesigned email templates: list + send a sample (or all) to
    # an entered address using Danbyte's SMTP config.
    path("deployment/email/templates/", deployment.email_templates,
         name="deployment-email-templates"),
    path("deployment/email/templates/<slug:key>/", deployment.email_template_html,
         name="deployment-email-template-html"),
    path("deployment/email/preview/", deployment.email_send_preview,
         name="deployment-email-preview"),
    # Emergency "sign everyone out" - deletes all sessions (users.manage).
    path("deployment/end-all-sessions/", deployment.deployment_end_all_sessions,
         name="deployment-end-all-sessions"),
    # Custom browser-tab favicon (upload / clear) - users.manage only.
    path("deployment/favicon/", deployment.deployment_favicon,
         name="deployment-favicon"),
    path("deployment/logo/", deployment.deployment_logo,
         name="deployment-logo"),
    # Optional built-in device fields - admin-controlled visibility.
    path("deployment/secret-stores/", deployment.secret_store_providers_view,
         name="deployment-secret-stores"),
    path("deployment/own-values/", deployment.tenants_with_own_values,
         name="deployment-own-values"),
    path("deployment/device-fields/", deployment.device_field_visibility,
         name="deployment-device-fields"),
    # Floor-plan tile popover - deployment default (the tenant override rides
    # tenant-settings/, like device fields).
    path("deployment/floorplan-popover/", deployment.floorplan_popover,
         name="deployment-floorplan-popover"),
    # Topology Diagram card lines - deployment default (the tenant override
    # rides tenant-settings/topology-card/).
    path("deployment/topology-card/", deployment.topology_card,
         name="deployment-topology-card"),
    path("deployment/component-popover/", deployment.component_popover,
         name="deployment-component-popover"),
    path("component-popover/", deployment.component_popover_effective,
         name="component-popover"),
    # Per-tenant overrides (tenant admins; see core/tenant_settings.py).
    path("tenant-settings/", tenant_settings_mod.tenant_settings,
         name="tenant-settings"),
    path("tenant-settings/email/test/", tenant_settings_mod.tenant_test_email,
         name="tenant-settings-email-test"),
    path("tenant-settings/digest/test/", tenant_settings_mod.tenant_test_digest,
         name="tenant-settings-digest-test"),
    path("tenant-settings/report-cover/", tenant_settings_mod.tenant_report_cover,
         name="tenant-settings-report-cover"),
    # First-run onboarding wizard state (any tenant member; core/tenant_settings).
    path("onboarding/", tenant_settings_mod.onboarding_state, name="onboarding"),
    # First-time setup wizard and the getting-started list (core/setup.py).
    path("setup/", core_setup.setup_state, name="setup"),
    path("setup/complete/", core_setup.setup_complete, name="setup-complete"),
    path("setup/checklist/", core_setup.setup_checklist, name="setup-checklist"),
    path("setup/checklist/dismiss/", core_setup.setup_checklist_dismiss,
         name="setup-checklist-dismiss"),
    # Per-SITE settings (email v1) - site-admin gated, see core.site_settings.
    path("sites/<uuid:site_id>/settings/", site_settings_mod.site_settings,
         name="site-settings"),
    path("sites/<uuid:site_id>/settings/email/test/",
         site_settings_mod.site_test_email, name="site-settings-email-test"),
    # This tenant's floor-plan popover config (tenant admin).
    path("tenant-settings/floorplan-popover/",
         tenant_settings_mod.tenant_floorplan_popover,
         name="tenant-floorplan-popover"),
    # This tenant's topology card lines (tenant admin).
    path("tenant-settings/topology-card/",
         tenant_settings_mod.tenant_topology_card,
         name="tenant-topology-card"),
    # Effective device-field visibility - readable by any member.
    path("device-fields/", tenant_settings_mod.device_fields_view,
         name="device-fields"),
    # Effective floor-plan popover config - readable by any member (the canvas
    # needs it to render a popover at all).
    path("floorplan-popover/", tenant_settings_mod.floorplan_popover_view,
         name="floorplan-popover"),
    # Effective topology card lines - readable by any member (the Diagram
    # and the device form's inherit preview).
    path("topology-card/", tenant_settings_mod.topology_card_view,
         name="topology-card"),
    # The default prefix for the caller's own site, if they have exactly one.
    path("my-default-prefix/", tenant_settings_mod.my_default_prefix,
         name="my-default-prefix"),
    # In-app updates - current version + available releases (users.manage).
    path("health/", deployment.health, name="health"),
    path("system/info/", deployment.system_info, name="system-info"),
    path("system/sbom/", deployment.system_sbom, name="system-sbom"),
    path("system/updates/", deployment.system_updates, name="system-updates"),
    path("system/sync-entries/", sync_entries, name="system-sync-entries"),
    path("system/upgrade-notes/", deployment.upgrade_notes, name="system-upgrade-notes"),
    path("system/upgrade-notes/ack/", deployment.upgrade_notes_ack,
         name="system-upgrade-notes-ack"),
    # Release highlights for the signed-in user (core.whats_new).
    path("whats-new/", whats_new_api.whats_new_state, name="whats-new"),
    path("whats-new/seen/", whats_new_api.whats_new_seen, name="whats-new-seen"),
    path("system/upgrade/", upgrade.system_upgrade, name="system-upgrade"),
    path("system/upgrade/upload/", upgrade.system_upgrade_upload,
         name="system-upgrade-upload"),
    path("system/upgrade/status/", upgrade.system_upgrade_status,
         name="system-upgrade-status"),
    path("system/upgrade/cancel/", upgrade.system_upgrade_cancel,
         name="system-upgrade-cancel"),
    # LDAP / Active Directory (admin, users.manage).
    path("deployment/prove/", prove_setting.ProveSetting.as_view(), name="deployment-prove"),
    path("deployment/ldap/", ldap_settings, name="deployment-ldap"),
    path("deployment/ldap/test/", ldap_test, name="deployment-ldap-test"),
    path("deployment/ldap/test-login/", ldap_test_login, name="deployment-ldap-test-login"),
    path("deployment/ldap/groups/", ldap_groups, name="deployment-ldap-groups"),
    # Per-tenant directory override (tenant admins).
    path("tenant-settings/ldap/", tenant_ldap_settings, name="tenant-ldap"),
    path("tenant-settings/ldap/test/", tenant_ldap_test, name="tenant-ldap-test"),
    path("tenant-settings/ldap/test-login/", tenant_ldap_test_login,
         name="tenant-ldap-test-login"),
    path("tenant-settings/ldap/groups/", tenant_ldap_groups,
         name="tenant-ldap-groups"),
    path("prefs/dashboard/", dashboard_prefs.dashboard_pref,
         name="dashboard-pref"),
    path("prefs/sidebar/default/", sidebar_prefs.sidebar_default,
         name="sidebar-pref-default"),
    path("prefs/columns/", column_prefs.column_prefs_bulk, name="column-prefs-bulk"),
    path("prefs/columns/<slug:table_id>/", column_prefs.column_pref,
         name="column-pref"),
    path("prefs/columns/<slug:table_id>/default/",
         column_prefs.column_pref_default, name="column-pref-default"),
    path("prefs/presets/", layout_presets.presets, name="layout-presets"),
    path("prefs/presets/<uuid:pk>/", layout_presets.preset_detail,
         name="layout-preset"),
    path("prefs/presets/<uuid:pk>/reset/", layout_presets.preset_reset,
         name="layout-preset-reset"),
    # Signed by the target's secret, not a session: see integrations.script_targets.
    path("deploy-runs/<uuid:run_id>/result/", DeployResultView.as_view(),
         name="deploy-run-result"),
    *router.urls,
]
