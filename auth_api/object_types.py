"""Registry of object types that RBAC object-permissions can target.

A single source of truth mapping a ``slug`` (Django ``model._meta.model_name``)
to its model + a friendly label + a UI group. The DRF enforcement layer derives
the slug from each viewset's model automatically, so *registering* a type here is
what makes it RBAC-controlled; an unregistered model falls back to the legacy
"any authenticated user in the tenant" behaviour.

Permissions act over these actions: view / add / change / delete plus the
capability verbs connect / reveal. The capability verbs are additive and
independent - they are never implied by change; a type only honours a verb if
its viewset checks it (e.g. a credential's ``reveal`` action). Granting an
unused verb on a type that ignores it is harmless.
"""
from __future__ import annotations

from functools import lru_cache

from django.apps import apps

# view/add/change/delete are the CRUD verbs; connect/reveal are capability verbs
# checked only by the viewsets that opt into them. ACTIONS is the full grantable
# universe (used to validate a grant's actions); it is intentionally permissive
# so a wildcard grant covers every verb.
CRUD_ACTIONS = ["view", "add", "change", "delete"]
ACTIONS = [*CRUD_ACTIONS, "connect", "reveal", "subscribe", "grant_superuser", "run", "trust",
           "view_credits", "set_default", "view_config", "view_cost", "provision", "scan",
           "deploy", "use", "approve", "approve_business", "merge", "merge_unapproved", "override_block",
           "hand_over_unasked"]

# Verbs a "*" grant never carries, whatever it lists: they reach a type only
# through a grant that names it. merge_unapproved gets past the second person a
# tenant asks for, so "all types" with every verb ticked must not hand it out;
# override_block gets past a compliance rule set to block.
NAMED_ONLY_VERBS: frozenset[str] = frozenset({"merge_unapproved", "override_block"})

# Types an "all object types" ("*") grant does NOT reach. Adding or changing
# these IS administration - accounts, group membership and the grants
# themselves - so a grant reaches them only by naming them, and change on
# "user" is what makes someone an administrator. Keyed on fixed slugs, never on
# the "Access" group label, so a plugin cannot join or leave the set by picking
# a label. Migration auth_api 0024 keeps a frozen copy; a test pins the two.
ACCESS_TYPES: tuple[str, ...] = ("user", "group", "objectpermission")
#: What "*" doesn't reach besides: what people wrote in a problem they reported
#: is for who works on it, not for everybody who may view everything.
PERSONAL_TYPES: tuple[str, ...] = ("problem",)
WILDCARD_EXCLUDED: frozenset[str] = frozenset(ACCESS_TYPES + PERSONAL_TYPES)


def grant_covers(object_types, slug: str) -> bool:
    """Whether a grant's ``object_types`` reaches ``slug``: named outright, or
    through the ``"*"`` wildcard when ``slug`` is not one of ACCESS_TYPES."""
    types = object_types or []
    if slug in types:
        return True
    return "*" in types and slug not in WILDCARD_EXCLUDED


def announced(object_types, slug: str) -> bool:
    """Whether what listens to changes of ``object_types`` - a webhook, an
    automation target, a pipeline - hears of ``slug``. Never of
    :data:`PERSONAL_TYPES`, whatever it lists: they may be hidden from others."""
    types = object_types or []
    return slug not in PERSONAL_TYPES and ("*" in types or slug in types)


# Which capability verbs a *specific* type actually honours - only these are
# advertised for that type in the permission form, so the UI never offers e.g.
# "reveal on a Site". A type absent here advertises the CRUD verbs alone. The
# verb still has to be checked by the type's viewset to have any effect; this map
# only governs what the picker surfaces.
CAPABILITY_VERBS: dict[str, list[str]] = {
    "devicecredential": ["reveal"],
    # A shared credential reveals like a device credential. use: sign in with it
    # in the SSH terminal, on the machines its scope covers, without reading it.
    # Discovery uses them without; no built-in role carries it.
    "sharedcredential": ["reveal", "use"],
    # Nothing shows these two. reveal: have them sent to another server, which
    # is as good as reading them (core.secret_routes).
    "snmpprofile": ["reveal"],
    "prtgcredential": ["reveal"],
    # Start a discovery run (#451): Danbyte logs in to the profile's hosts
    # with their stored credentials. Never implied by change, and no
    # built-in role carries it.
    "inventoryprofile": ["scan"],
    # Execute a script, and mark one trusted (trusted scripts reach the
    # database directly, so that verb is its own grant).
    "script": ["run", "trust"],
    # Make a blueprint's objects at a site (#542). Never implied by change or
    # add; each object still needs add on its own type at that site.
    "blueprint": ["deploy"],
    # A change set (#582). merge: put it live, each change still needing its own
    # live right. approve: be the second person. approve_business: decide
    # whether and when it goes live, without any right to edit. merge_unapproved: merge without
    # one where the tenant asks for it (NAMED_ONLY_VERBS).
    "changeset": ["approve", "approve_business", "merge", "merge_unapproved"],
    # Put a change live although a rule set to block merging would newly fail
    # (#580), with a reason. NAMED_ONLY_VERBS.
    "compliancerule": ["override_block"],
    # An SSID's PSK is a credential, so revealing it is its own grant (#68);
    # an IPsec profile's pre-shared key the same (#168).
    "wirelesslan": ["reveal"],
    "ipsecprofile": ["reveal"],
    # A routing keychain holds the BGP / OSPF / IS-IS key.
    "routingkeychain": ["reveal"],
    # An SSH RPKI cache's private key.
    "rpkicache": ["reveal"],
    # An FHRP group's authentication key (#383).
    "fhrpgroup": ["reveal"],
    # Read the device's running configuration from Oxidized (#35). A config
    # holds communities, hashes and keys, so device.view never implies it.
    "device": ["connect", "view_config"],
    # The same for a virtual router modelled as a VM (#384).
    # Send an intended VM to an automation runner to be built. Danbyte
    # never calls a hypervisor's write API; the runner does the build.
    # connect: the in-browser SSH terminal to the VM, as for a device. No
    # built-in role carries it, for either type.
    "virtualmachine": ["connect", "view_config", "provision"],
    # Self-service opt-in/opt-out on the Notifications page.
    "notificationchannel": ["subscribe"],
    # Hand over one's own on-call turn at once, without the other person saying
    # yes first (#245). Whoever may change the team can do that already.
    "oncallteam": ["hand_over_unasked"],
    # An agreement's service credits are money; seeing them is its own grant.
    "slaagreement": ["view_credits"],
    # A support contract's cost is commercial data; seeing it is its own
    # grant, as an agreement's credits are.
    "supportcontract": ["view_cost"],
    # Choose the view a bare /topology opens for the whole tenant. Tenant
    # admins may without it; its row limits say which views may be chosen.
    "topologyview": ["set_default"],
    # Set or clear is_superuser on accounts. Superuser is global, so ONLY a
    # tenant-unscoped grant carrying this verb counts (checked with
    # tenant=None); a tenant-scoped one is ignored by construction.
    "user": ["grant_superuser"],
}

# (app_label.ModelName, label, group). Order drives the form's grouping.
_ENTRIES: list[tuple[str, str, str]] = [
    # ─── Organization ───────────────────────────────────────────────
    ("core.Tenant", "Tenants", "Organization"),
    ("core.TenantGroup", "Tenant groups", "Organization"),
    ("api.Region", "Regions", "Organization"),
    ("api.Site", "Sites", "Organization"),
    # Grantable "site admin" surface: change + sites=[X] (to users OR groups)
    # makes its holders admins of site X's settings pages. Scoped via
    # SITE_PATHS["sitesettings"] = "site".
    ("core.SiteSettings", "Site settings", "Organization"),
    ("api.Location", "Locations", "Organization"),
    ("api.LocationType", "Location types", "Organization"),
    ("api.AreaType", "Area types", "Organization"),
    ("api.BuildingMaterial", "Building materials", "Organization"),
    ("api.Room", "Rooms", "Organization"),
    ("api.Contact", "Contacts", "Organization"),
    ("api.ContactGroup", "Contact groups", "Organization"),
    ("api.ContactRole", "Contact roles", "Organization"),
    ("api.ContactAssignment", "Contact assignments", "Organization"),
    # ─── Circuits ───────────────────────────────────────────────────
    ("api.Provider", "Providers", "Circuits"),
    ("api.ProviderNetwork", "Provider networks", "Circuits"),
    ("api.CircuitType", "Circuit types", "Circuits"),
    ("api.Circuit", "Circuits", "Circuits"),
    ("api.CircuitTermination", "Circuit terminations", "Circuits"),
    # ─── Facilities ────────────────────────────────────────────
    ("api.PowerPanel", "Power panels", "Facilities"),
    ("api.PowerFeed", "Power feeds", "Facilities"),
    ("api.CoolingSource", "Cooling sources", "Facilities"),
    ("api.CoolingFeed", "Cooling feeds", "Facilities"),
    # ─── Wireless ───────────────────────────────────────────────────
    ("api.WirelessLANGroup", "Wireless LAN groups", "Wireless"),
    ("api.WirelessLAN", "Wireless LANs", "Wireless"),
    # ─── VPN ────────────────────────────────────────────────────────
    ("api.TunnelGroup", "Tunnel groups", "VPN"),
    ("api.IPSecProfile", "IPSec profiles", "VPN"),
    ("api.Tunnel", "Tunnels", "VPN"),
    ("api.TunnelTermination", "Tunnel terminations", "VPN"),
    ("api.L2VPN", "L2VPNs", "VPN"),
    ("api.L2VPNTermination", "L2VPN terminations", "VPN"),
    # ─── IPAM ───────────────────────────────────────────────────────
    ("api.Aggregate", "Aggregates", "IPAM"),
    ("api.Prefix", "Prefixes", "IPAM"),
    ("api.IPRange", "IP ranges", "IPAM"),
    ("api.IPAddress", "IP addresses", "IPAM"),
    ("api.RIR", "RIRs", "IPAM"),
    ("api.ASN", "ASNs", "IPAM"),
    ("api.VLAN", "VLANs", "IPAM"),
    ("api.Zone", "Zones", "IPAM"),
    ("api.VLANGroup", "VLAN groups", "IPAM"),
    ("api.VRF", "VRFs", "IPAM"),
    ("api.RouteTarget", "Route targets", "IPAM"),
    ("api.FHRPGroup", "FHRP groups", "IPAM"),
    ("api.FHRPGroupAssignment", "FHRP group assignments", "IPAM"),
    ("api.IPRole", "IP roles", "IPAM"),
    ("api.PrefixRole", "Prefix roles", "IPAM"),
    ("api.NATRule", "NAT rules", "IPAM"),
    ("routing.PrefixList", "Prefix lists", "Routing"),
    ("routing.PrefixListRule", "Prefix list rules", "Routing"),
    ("routing.Community", "Communities", "Routing"),
    ("routing.CommunityList", "Community lists", "Routing"),
    ("routing.CommunityListRule", "Community list rules", "Routing"),
    ("routing.ASPathList", "AS-path lists", "Routing"),
    ("routing.ASPathListRule", "AS-path list rules", "Routing"),
    ("routing.RoutingPolicy", "Routing policies", "Routing"),
    ("routing.RoutingPolicyRule", "Routing policy rules", "Routing"),
    ("routing.RoutingKeychain", "Routing keychains", "Routing"),
    ("routing.BFDProfile", "BFD profiles", "Routing"),
    ("routing.RPKICache", "RPKI caches", "Routing"),
    ("routing.ROA", "ROAs", "Routing"),
    ("routing.StaticRoute", "Static routes", "Routing"),
    ("routing.PolicyRule", "Policy rules", "Routing"),
    ("routing.BGPInstance", "BGP instances", "Routing"),
    ("routing.BGPAddressFamily", "BGP address families", "Routing"),
    ("routing.Redistribution", "Redistributions", "Routing"),
    ("routing.BGPPeerGroup", "BGP peer groups", "Routing"),
    ("routing.BGPSession", "BGP sessions", "Routing"),
    ("routing.BGPNeighborAF", "BGP neighbour address families", "Routing"),
    ("routing.OSPFArea", "OSPF areas", "Routing"),
    ("routing.OSPFInstance", "OSPF instances", "Routing"),
    ("routing.OSPFInterface", "OSPF interfaces", "Routing"),
    ("routing.ISISInstance", "IS-IS instances", "Routing"),
    ("routing.ISISInterface", "IS-IS interfaces", "Routing"),
    ("routing.EIGRPInstance", "EIGRP instances", "Routing"),
    ("routing.EIGRPInterface", "EIGRP interfaces", "Routing"),
    ("routing.VTEP", "VTEPs", "Routing"),
    ("routing.VTEPMembership", "VTEP memberships", "Routing"),
    ("routing.EthernetSegment", "Ethernet segments", "Routing"),
    ("routing.EthernetSegmentMember", "Ethernet segment members", "Routing"),
    ("routing.LDPInstance", "LDP instances", "Routing"),
    ("zabbix.ZabbixConnection", "Zabbix connections", "Monitoring"),
    ("zabbix.ZabbixHostLink", "Zabbix host links", "Monitoring"),
    ("zabbix.ZabbixChange", "Zabbix pending changes", "Monitoring"),
    ("zabbix.ZabbixProvisionRule", "Zabbix provisioning rules", "Monitoring"),
    ("zabbix.ZabbixMaintenance", "Zabbix maintenance windows", "Monitoring"),
    ("zabbix.ZabbixAdoptionRule", "Zabbix adoption rules", "Monitoring"),
    ("prtg.PrtgConnection", "PRTG connections", "Monitoring"),
    ("prtg.PrtgDeviceLink", "PRTG device links", "Monitoring"),
    ("prtg.PrtgSensor", "PRTG sensors", "Monitoring"),
    ("prtg.PrtgChange", "PRTG pending changes", "Monitoring"),
    ("prtg.PrtgAdoptionRule", "PRTG adoption rules", "Monitoring"),
    ("prtg.PrtgHostFacts", "PRTG system information", "Monitoring"),
    ("prtg.PrtgSensorPin", "PRTG sensor pins", "Monitoring"),
    ("prtg.PrtgSensorOverride", "PRTG sensor overrides", "Monitoring"),
    ("prtg.PrtgPolicy", "PRTG policies", "Monitoring"),
    ("prtg.PrtgRetireRule", "PRTG retirement rules", "Monitoring"),
    ("prtg.PrtgSensorProfile", "PRTG sensor profiles", "Monitoring"),
    ("prtg.PrtgSensorDefinition", "PRTG sensor definitions", "Monitoring"),
    ("prtg.PrtgCredential", "PRTG credentials", "Monitoring"),
    ("prtg.PrtgGroupLink", "PRTG layout groups", "Monitoring"),
    ("oxidized.OxidizedConnection", "Oxidized connections", "Integrations"),
    ("oxidized.OxidizedNodeLink", "Oxidized node links", "Integrations"),
    ("api.Service", "Services", "IPAM"),
    ("api.ServiceTemplate", "Service templates", "IPAM"),
    # ─── DCIM ───────────────────────────────────────────────────────
    ("api.Device", "Devices", "DCIM"),
    ("api.DeviceType", "Device types", "DCIM"),
    ("api.ModuleType", "Module types", "DCIM"),
    # Its endpoints gate on device and module type rights
    # (api.model_pack_install); listed so its change log reads like theirs.
    ("api.ModelPack", "3D model packs", "DCIM"),
    # Parts seated in cabled ports (api.port_plugs); its endpoints gate on
    # module type rights, as the parts come with the module types.
    ("api.AccessoryType", "Pluggables", "DCIM"),
    ("api.DeviceRole", "Device roles", "DCIM"),
    ("api.PlatformGroup", "Platform groups", "DCIM"),
    ("api.Platform", "Platforms", "DCIM"),
    # Their endpoints gate on the platform's rights (api.platform_software_api);
    # listed so their change log can be read.
    ("api.PlatformVersion", "Platform versions", "DCIM"),
    ("api.PlatformTarget", "Platform targets", "DCIM"),
    # Applications and installed software (#436).
    ("api.Application", "Applications", "DCIM"),
    ("api.InstalledSoftware", "Installed software", "DCIM"),
    ("api.ApplicationGroup", "Application groups", "DCIM"),
    ("api.ApplicationGroupMember", "Application group members", "DCIM"),
    ("api.ApplicationGroupAssignment", "Application group assignments", "DCIM"),
    # Device profiles: a use case given to devices and VMs in one step.
    ("profiles.DeviceProfile", "Device profiles", "DCIM"),
    ("profiles.DeviceProfileAssignment", "Device profile assignments", "DCIM"),
    # Application flows (#163).
    ("api.ApplicationFlow", "Application flows", "DCIM"),
    # Device dependencies and the media catalog they use (#450).
    ("api.DeviceDependency", "Device dependencies", "DCIM"),
    ("api.DependencyMedium", "Dependency media", "DCIM"),
    # Flows with variable ends ("the hosts of an application"); the resolver
    # documents them as generated flows. A tenant-wide catalog; the
    # exclusions are part of their requirement.
    ("api.ApplicationFlowRequirement", "Application flow requirements", "DCIM"),
    ("api.Manufacturer", "Manufacturers", "DCIM"),
    # Support & warranty coverage (#421).
    ("api.SupportContract", "Support contracts", "DCIM"),
    ("api.SupportCoverage", "Support coverage", "DCIM"),
    ("api.Rack", "Racks", "DCIM"),
    ("api.RackRole", "Rack roles", "DCIM"),
    ("api.RackType", "Rack types", "DCIM"),
    ("api.RackTypeAccessory", "Rack type accessories", "DCIM"),
    ("api.RackPathway", "Rack pathways", "DCIM"),
    ("api.Cabinet", "Cabinets", "DCIM"),
    ("api.CabinetRole", "Cabinet roles", "DCIM"),
    ("api.CabinetType", "Cabinet types", "DCIM"),
    ("api.CableType", "Cable types", "DCIM"),
    ("api.TrayType", "Tray types", "DCIM"),
    ("api.Interface", "Interfaces", "DCIM"),
    ("api.MACAddress", "MAC addresses", "DCIM"),
    ("api.FrontPort", "Front ports", "DCIM"),
    ("api.RearPort", "Rear ports", "DCIM"),
    ("api.ConsolePort", "Console ports", "DCIM"),
    ("api.ConsoleServerPort", "Console server ports", "DCIM"),
    ("api.PowerPort", "Power ports", "DCIM"),
    ("api.PowerOutlet", "Power outlets", "DCIM"),
    ("api.CoolingIntake", "Cooling intakes", "DCIM"),
    ("api.CoolingOutflow", "Cooling outflows", "DCIM"),
    ("api.InterfaceTemplate", "Interface templates", "DCIM"),
    ("api.ConsolePortTemplate", "Console port templates", "DCIM"),
    ("api.ConsoleServerPortTemplate", "Console server port templates", "DCIM"),
    ("api.PowerPortTemplate", "Power port templates", "DCIM"),
    ("api.PowerOutletTemplate", "Power outlet templates", "DCIM"),
    ("api.CoolingIntakeTemplate", "Cooling intake templates", "DCIM"),
    ("api.CoolingOutflowTemplate", "Cooling outflow templates", "DCIM"),
    ("api.RearPortTemplate", "Rear port templates", "DCIM"),
    ("api.FrontPortTemplate", "Front port templates", "DCIM"),
    ("api.Cable", "Cables", "DCIM"),
    ("api.CableRoute", "Cable routes", "DCIM"),
    ("api.CableWay", "Cable routes in racks", "DCIM"),
    ("api.PortReservation", "Port reservations", "DCIM"),
    ("api.VirtualChassis", "Virtual chassis", "DCIM"),
    ("api.Station", "Stations", "DCIM"),
    ("api.IoSystem", "I/O systems", "DCIM"),
    ("api.FloorPlan", "Floor plans", "DCIM"),
    ("api.FloorPlanStack", "Floor plan stacks", "DCIM"),
    ("api.FloorPlanTile", "Floor-plan tiles", "DCIM"),
    ("api.FloorPlanDrawing", "Floor-plan drawings", "DCIM"),
    ("api.FloorPlanTray", "Floor-plan cable trays", "DCIM"),
    ("api.TrayLaneSet", "Cable tray lanes", "DCIM"),
    ("api.FloorPlanRaisedFloorArea", "Floor-plan raised floors", "DCIM"),
    ("api.FloorPlanWall", "Floor-plan walls", "DCIM"),
    ("api.FloorPlanArea", "Floor-plan areas", "DCIM"),
    ("api.FloorPlanLabel", "Floor-plan labels", "DCIM"),
    ("api.FloorPlanCablePath", "Floor-plan cable paths", "DCIM"),
    ("api.SiteMarker", "Site-map markers", "DCIM"),
    ("api.SiteMapOutline", "Site-map outlines", "DCIM"),
    ("api.TopologyView", "Topology views", "DCIM"),
    ("api.AuxPort", "Aux ports", "DCIM"),
    ("api.Antenna", "Antennas", "DCIM"),
    ("api.AuxPortTemplate", "Aux port templates", "DCIM"),
    ("api.AntennaTemplate", "Antenna templates", "DCIM"),
    ("api.DeviceBay", "Device bays", "DCIM"),
    ("api.DeviceBayTemplate", "Device bay templates", "DCIM"),
    ("api.DeviceTypeService", "Device-type services", "DCIM"),
    ("api.Module", "Modules", "DCIM"),
    ("api.ModuleBay", "Module bays", "DCIM"),
    ("api.ModuleBayTemplate", "Module bay templates", "DCIM"),
    ("api.ModuleInterfaceTemplate", "Module interface templates", "DCIM"),
    ("api.ModulePowerPortTemplate", "Module power port templates", "DCIM"),
    ("api.ModuleRearPortTemplate", "Module rear port templates", "DCIM"),
    ("api.ModuleFrontPortTemplate", "Module front port templates", "DCIM"),
    ("api.InventoryItem", "Inventory items", "DCIM"),
    ("api.InventoryItemTemplate", "Inventory item templates", "DCIM"),
    # ─── Virtualization ─────────────────────────────────────────────
    ("api.Cluster", "Clusters", "Virtualization"),
    ("api.ClusterType", "Cluster types", "Virtualization"),
    ("api.ClusterGroup", "Cluster groups", "Virtualization"),
    ("api.VirtualMachine", "Virtual machines", "Virtualization"),
    ("api.VirtualMachineGroup", "VM groups", "Virtualization"),
    ("api.VMInterface", "VM interfaces", "Virtualization"),
    ("api.VirtualDisk", "Virtual disks", "Virtualization"),
    ("api.VirtualSwitch", "Virtual switches", "Virtualization"),
    # ─── Governance / monitoring ────────────────────────────────────
    ("monitoring.CheckTemplate", "Check templates", "Monitoring"),
    ("monitoring.CheckAssignment", "Check assignments", "Monitoring"),
    # SNMP profiles are credentials - unregistered they'd fall back to "any
    # tenant member may write", which is exactly wrong for secrets.
    ("monitoring.SnmpProfile", "SNMP profiles", "Monitoring"),
    # Device credentials link a device to an externally-stored secret. Danbyte
    # holds only the reference; revealing the secret is its own `reveal` verb.
    ("monitoring.DeviceCredential", "Device credentials", "Monitoring"),
    ("monitoring.SharedCredential", "Shared credentials", "Monitoring"),
    ("monitoring.ConnectProtocol", "Connect protocols", "Monitoring"),
    ("monitoring.SnmpSensor", "SNMP sensors", "Monitoring"),
    ("monitoring.WatchedEndpoint", "Watched endpoints", "Monitoring"),
    ("monitoring.RedfishEndpoint", "BMC (Redfish) endpoints", "Monitoring"),
    # Observed certificates are public data, but which endpoints a tenant
    # runs is not - so viewing the inventory is a grantable permission.
    ("monitoring.Certificate", "Certificates", "Monitoring"),
    # Bindings say *which of your endpoints* serve a certificate - the blast
    # radius of an expiry, and a map of your estate. Grantable separately.
    ("monitoring.CertificateBinding", "Certificate bindings", "Monitoring"),
    # Assignments are intent - which object *should* present a certificate.
    # Writable source of truth, so its own add/change/delete grant.
    ("monitoring.CertificateAssignment", "Certificate assignments", "Monitoring"),
    ("monitoring.CertificateRequest", "Certificate requests", "Monitoring"),
    ("monitoring.Issuer", "Certificate issuers", "Monitoring"),
    ("monitoring.AcmeOrder", "ACME orders", "Monitoring"),
    ("monitoring.SSHHostKey", "SSH host keys", "Monitoring"),
    ("monitoring.NotificationChannel", "Notification channels", "Monitoring"),
    ("monitoring.NotificationSubscription", "Notification subscriptions", "Monitoring"),
    ("monitoring.AlertRule", "Alert rules", "Monitoring"),
    ("monitoring.PortUtilizationRule", "Port utilization rules", "Monitoring"),
    ("monitoring.Silence", "Silences", "Monitoring"),
    ("monitoring.MaintenanceEvent", "Maintenance events", "Monitoring"),
    ("monitoring.EventImpact", "Event impacts", "Monitoring"),
    # Covers the agreement's check groups, members and exclusions too.
    ("monitoring.SlaAgreement", "SLA agreements", "Monitoring"),
    ("monitoring.HolidayCalendar", "Holiday calendars", "Monitoring"),
    ("monitoring.SlaIncidentCause", "SLA incident causes", "Monitoring"),
    ("monitoring.SlaTemplate", "SLA templates", "Monitoring"),
    ("monitoring.MonitoringPolicy", "Monitoring policies", "Monitoring"),
    ("monitoring.MonitoringProfile", "Monitoring profiles", "Monitoring"),
    ("monitoring.MonitoringDenySubnet", "Monitoring deny subnets", "Monitoring"),
    ("compliance.ComplianceRule", "Compliance rules", "Governance"),
    # Which rules of a ready-made pack the tenant added or left out. Written
    # with the rules' own grant; this one reads its change log.
    ("compliance.CompliancePack", "Compliance rule packs", "Governance"),
    # Which roles and statuses the packs' rules mean. As above.
    ("compliance.CompliancePlace", "Compliance: what is what", "Governance"),
    # Acknowledge, snooze and reopen a rule's violations. Its own grant: rule
    # editing never implies triage, nor triage rule editing. Tenant-wide - a
    # row names its object generically, and the triage endpoint checks that
    # the caller may view each object (see site_paths.SITE_PATHS).
    ("compliance.ComplianceTriage", "Compliance triage", "Governance"),
    # A tenant's own end-of-life products and their cycles, for what the
    # public catalog lacks. Tenant-wide like applications and platforms; the
    # sources' catalog rows (tenant NULL) are not reachable through it.
    ("compliance.EolProduct", "End-of-life products", "Governance"),
    # A decision about one vulnerability record (#451): not applicable or
    # risk accepted, for a device, VM, platform, application or the tenant.
    # Site scope follows the host; the rest is tenant-wide.
    ("vulnerabilities.VulnerabilityException", "Vulnerability exceptions", "Governance"),
    # On-call (#245). A team covers its rotations and shifts, and shows name,
    # phone and email of its people, also without the right on contacts.
    ("oncall.OnCallTeam", "On-call teams", "Monitoring"),
    ("oncall.OnCallAbsence", "On-call absences", "Monitoring"),
    # What users report. The people of a team see the problems of their team
    # without it (problems.access).
    ("problems.Problem", "Problems", "Monitoring"),
    ("problems.ProblemRule", "Problem rules", "Monitoring"),
    # ─── Customize ──────────────────────────────────────────────────
    ("api.Status", "Statuses", "Customize"),
    ("api.SensitivityLabel", "Sensitivity labels", "Customize"),
    # CustomField + CustomFieldGroup live in the `customization` app, not `api` -
    # the old "api.CustomField" path silently failed to resolve (LookupError →
    # skipped), leaving custom-field management RBAC-uncontrolled.
    ("customization.CustomField", "Custom fields", "Customize"),
    ("customization.CustomFieldGroup", "Custom field groups", "Customize"),
    ("api.ConfigContext", "Config contexts", "Customize"),
    ("api.ExportTemplate", "Export templates", "Customize"),
    ("api.ConfigBundle", "Config bundles", "Customize"),
    ("api.LabelTemplate", "Label templates", "Customize"),
    ("api.DocumentCategory", "Document categories", "Customize"),
    # Documents (files/links) attach to any object; their own view/add/change/
    # delete grant. Row/site access follows the target object via object_site_id.
    ("api.Document", "Documents", "Records"),
    ("api.FloorTileType", "Floor tile types", "Customize"),
    ("core.Tag", "Tags", "Customize"),
    # ─── Integrations ───────────────────────────────────────────────
    ("scripting.Script", "Scripts", "Integrations"),
    ("scripting.ScriptRun", "Script runs", "Integrations"),
    ("integrations.Webhook", "Webhooks", "Integrations"),
    ("integrations.AutomationTarget", "Automation targets", "Integrations"),
    ("integrations.DeployRun", "Config deploy runs", "Integrations"),
    ("integrations.DeployPipeline", "Deploy pipelines", "Integrations"),
    ("integrations.DeployPipelineRun", "Deploy pipeline runs", "Integrations"),
    ("integrations.DeviceConfigSnapshot", "Device config snapshots", "Integrations"),
    ("integrations.DeviceConfigState", "Device config state", "Integrations"),
    ("integrations.WindowsServerConnection", "Windows server connections", "Integrations"),
    ("integrations.VirtualizationSource", "Virtualization sources", "Integrations"),
    ("integrations.ServiceNowConnection", "ServiceNow connections", "Integrations"),
    ("integrations.ServiceNowLink", "ServiceNow linked records", "Integrations"),
    ("integrations.ServiceNowChange", "ServiceNow changes", "Integrations"),
    ("integrations.CatalystConnection", "Catalyst Center connections", "Integrations"),
    ("integrations.CatalystLink", "Catalyst Center linked devices", "Integrations"),
    ("integrations.CatalystChange", "Catalyst Center changes", "Integrations"),
    ("integrations.DhcpScope", "DHCP scopes", "Integrations"),
    ("integrations.DhcpReservation", "DHCP reservations", "Integrations"),
    ("integrations.DhcpLease", "DHCP leases", "Integrations"),
    ("integrations.DnsZone", "DNS zones", "Integrations"),
    ("integrations.DnsDrift", "DNS drift", "Integrations"),
    ("integrations.DnsRecord", "DNS records", "Integrations"),
    ("integrations.VirtChange", "Virtualization changes", "Integrations"),
    ("integrations.VirtNetwork", "Virtualization networks", "Integrations"),
    ("integrations.VirtPlacementRule", "Virtualization placement rules",
     "Integrations"),
    # Built-in discovery (#451): what to read and who authorised it. Runs
    # and their host results read with the profile's view.
    # Labelled as the UI names them; the slug stays ``inventoryprofile``.
    ("discovery.InventoryProfile", "Discovery profiles", "Integrations"),
    # ─── Planning ───────────────────────────────────────────────────
    ("planning.Board", "Boards", "Planning"),
    ("planning.TaskStatus", "Task statuses", "Planning"),
    ("planning.TaskLabel", "Task labels", "Planning"),
    ("planning.Task", "Tasks", "Planning"),
    ("planning.TaskLink", "Task links", "Planning"),
    ("planning.Milestone", "Milestones", "Planning"),
    ("planning.PlannedChange", "Planned changes", "Planning"),
    ("planning.ChangeSet", "Change sets", "Planning"),
    # Equipment sent between sites (docs/features/deliveries.md).
    ("deliveries.Delivery", "Deliveries", "Planning"),
    # Blueprints (#542): the catalog, and the record of each deploy.
    ("blueprints.Blueprint", "Blueprints", "Planning"),
    ("blueprints.BlueprintDeployment", "Blueprint deployments", "Planning"),
    # ─── Access (RBAC itself) ───────────────────────────────────────
    ("auth.User", "Users", "Access"),
    ("auth.Group", "Groups", "Access"),
    ("auth_api.ObjectPermission", "Permissions", "Access"),
]


# Dynamically-registered types - a plugin app appends here from its AppConfig
# (or its ``io.py``) so its models are RBAC-controlled + import/export-capable
# without editing this core list.
_DYNAMIC: list[tuple[str, str, str]] = []


def register_object_type(model_path: str, label: str, group: str) -> None:
    """Register a model (``"app_label.ModelName"``) as an RBAC object type.

    Lets a 3rd-party app expose its models to permissions + import/export. Call
    from the app's ``AppConfig.ready`` / ``io.py``. Idempotent.
    """
    if model_path not in {p for p, _, _ in _DYNAMIC + _ENTRIES}:
        _DYNAMIC.append((model_path, label, group))
        _registry.cache_clear()


@lru_cache(maxsize=1)
def _registry() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path, label, group in _ENTRIES + _DYNAMIC:
        app_label, model_name = path.split(".")
        try:
            model = apps.get_model(app_label, model_name)
        except LookupError:
            continue
        out[model._meta.model_name] = {
            "model": model,
            "label": label,
            "group": group,
        }
    return out


def is_registered(slug: str) -> bool:
    return slug in _registry()


def model_for(slug: str):
    entry = _registry().get(slug) if isinstance(slug, str) else None
    return entry["model"] if entry else None


def slug_for_model(model) -> str:
    return model._meta.model_name


def label_for(value: str) -> str | None:
    """Normalise an object-type reference - either an ``app.model`` label or a
    bare RBAC slug (``model_name``) - to the canonical ``app.model`` lower label,
    or ``None`` when it isn't a registered type.

    Generic-attachment callers (documents, journal notes) accept either form but
    must store the ``app.model`` label the view-permission gate
    (``django.apps.get_model``) resolves.
    """
    from django.apps import apps as _apps

    v = (value or "").strip()
    if not v:
        return None
    model = None
    if "." in v:
        try:
            model = _apps.get_model(v)
        except (LookupError, ValueError):
            model = None
    else:
        model = model_for(v)
    if model is None or not is_registered(model._meta.model_name):
        return None
    return model._meta.label_lower


def registry_payload() -> list[dict]:
    """[{slug, label, group, actions}] for the permission-form pickers. Each
    type advertises the CRUD verbs plus only the capability verbs it honours."""
    return [
        {
            "slug": slug,
            "label": e["label"],
            "group": e["group"],
            "actions": CRUD_ACTIONS + CAPABILITY_VERBS.get(slug, []),
        }
        for slug, e in _registry().items()
    ]
