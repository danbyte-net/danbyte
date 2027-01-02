// Registry of every list table that passes a `tableId` to <DataTable>.
//
// The `id` is that `tableId` AND the `<table_id>` slug in
// /api/prefs/columns/<table_id>/ - keep them in sync (and slug-safe). A table
// listed here keeps its column layout per user, can get a tenant default in
// Admin → Table defaults, and shows up in User → Preferences → Tables.
//
// `api` is the list endpoint the table's rows come from - the path the page
// fetches. DataTable asks /api/list-fields/ what those rows carry and offers
// every other field, and every custom field, as a hidden column (#243). Every
// entry must decide: `null` for rows that are not one list's rows (a custom
// report, rows nested in another object) - a wrong path offers wrong columns.
// routes/-table-registry.test.ts fails on a tableId missing from here, and
// api/tests_list_fields.py on an `api` that is not a list.
export interface TableMeta {
  id: string
  label: string
  /** Where the table lives, shown as a hint in the settings list. */
  area: string
  /** The list endpoint the rows come from, or null (see above). */
  api: string | null
  /** RBAC object-type slug for round-trip data export/import (`/api/io/<slug>/`).
   * Set where a re-importable data round-trip makes sense; the backend's
   * `/api/io/types/` still gates whether the control actually shows. */
  ioType?: string
  /** `false` keeps a sub-table (a tab on a detail page) out of the
   * Preferences and Table defaults lists; its layout still saves. */
  settings?: false
}

type Row = [
  id: string,
  label: string,
  area: string,
  api: string | null,
  extra?: { ioType?: string; settings?: false },
]

const sub = { settings: false } as const

// One row per table: id, label, area, api, extras. Kept as a table on
// purpose - prettier would spread each row over six lines.
// prettier-ignore
const ROWS: Row[] = [
  // ─── IPAM ──────────────────────────────────────────────────────────────
  ["prefixes", "Prefixes", "IPAM", "/api/prefixes/", { ioType: "prefix" }],
  ["prefix-ips", "Prefix · IPs", "IPAM", "/api/ips/"],
  ["prefix-embedded", "Prefixes (embedded)", "IPAM", "/api/prefixes/"],
  ["ip-embedded", "IPs (embedded)", "IPAM", "/api/ips/"],
  ["ips", "IP addresses", "IPAM", "/api/ips/"],
  ["ip-ranges", "IP ranges", "IPAM", "/api/ip-ranges/"],
  ["aggregates", "Aggregates", "IPAM", "/api/aggregates/"],
  ["rirs", "RIRs", "IPAM", "/api/rirs/"],
  ["asns", "ASNs", "IPAM", "/api/asns/"],
  ["vlans", "VLANs", "IPAM", "/api/vlans/", { ioType: "vlan" }],
  ["vlan-groups", "VLAN groups", "IPAM", "/api/vlan-groups/"],
  ["vrfs", "VRFs", "IPAM", "/api/vrfs/", { ioType: "vrf" }],
  ["route-targets", "Route targets", "IPAM", "/api/route-targets/", { ioType: "routetarget" }],
  ["statuses", "Statuses", "IPAM", "/api/statuses/", { ioType: "ipstatus" }],
  ["ip-roles", "IP roles", "IPAM", "/api/ip-roles/", { ioType: "iprole" }],
  ["prefix-roles", "Prefix roles", "IPAM", "/api/prefix-roles/", { ioType: "prefixrole" }],
  ["zones", "Zones", "IPAM", "/api/zones/"],
  ["services", "Services", "IPAM", "/api/services/", { ioType: "service" }],
  ["service-templates", "Service templates", "IPAM", "/api/service-templates/"],
  ["fhrp-groups", "FHRP groups", "IPAM", "/api/fhrp-groups/"],
  ["nat-rules", "NAT rules", "IPAM", "/api/nat-rules/"],
  ["nat-addresses", "Device and VM · Reached through NAT", "IPAM", "/api/nat-rules/", sub],
  ["macs", "MAC addresses", "IPAM", null],
  ["device-ips", "Device · IPs", "IPAM", "/api/ips/", sub],
  ["interface-ips", "Interface · IPs", "IPAM", "/api/ips/", sub],
  ["vm-ips", "VM · IPs", "IPAM", "/api/ips/", sub],
  ["location-prefixes", "Location · Prefixes", "IPAM", "/api/prefixes/", sub],
  ["vlan-embedded", "VRF · VLANs", "IPAM", "/api/vlans/", sub],
  ["zone-vlans", "Zone · VLANs", "IPAM", "/api/vlans/", sub],
  ["ip-dns-records", "IP · DNS records", "IPAM", null, sub],
  ["dns-name-addresses", "DNS name · Addresses", "IPAM", "/api/ips/", sub],
  ["dns-name-records", "DNS name · Records", "IPAM", "/api/dns-records/", sub],
  ["mac-interfaces", "MAC · Interfaces", "IPAM", null, sub],
  ["mac-ips", "MAC · IPs", "IPAM", null, sub],
  ["mac-sightings", "MAC · Sightings", "IPAM", null, sub],
  ["mac-vm-interfaces", "MAC · VM interfaces", "IPAM", null, sub],

  // ─── Routing ───────────────────────────────────────────────────────────
  ["static-routes", "Static routes", "Routing", "/api/routing/static-routes/", { ioType: "staticroute" }],
  ["routing-policies", "Routing policies", "Routing", "/api/routing/policies/", { ioType: "routingpolicy" }],
  ["prefix-lists", "Prefix lists", "Routing", "/api/routing/prefix-lists/", { ioType: "prefixlist" }],
  ["community-lists", "Community lists", "Routing", "/api/routing/community-lists/", { ioType: "communitylist" }],
  ["as-path-lists", "AS-path lists", "Routing", "/api/routing/as-path-lists/", { ioType: "aspathlist" }],
  ["communities", "Communities", "Routing", "/api/routing/communities/", { ioType: "community" }],
  ["routing-keychains", "Routing keychains", "Routing", "/api/routing/keychains/", { ioType: "routingkeychain" }],
  ["bfd-profiles", "BFD profiles", "Routing", "/api/routing/bfd-profiles/", { ioType: "bfdprofile" }],
  ["rpki-caches", "RPKI caches", "Routing", "/api/routing/rpki-caches/", { ioType: "rpkicache" }],
  ["roas", "ROAs", "Routing", "/api/routing/roas/", { ioType: "roa" }],
  ["ethernet-segments", "Ethernet segments", "Routing", "/api/routing/ethernet-segments/", { ioType: "ethernetsegment" }],
  ["bgp-sessions", "BGP sessions", "Routing", "/api/routing/bgp-sessions/", { ioType: "bgpsession" }],
  ["bgp-peer-groups", "BGP peer groups", "Routing", "/api/routing/bgp-peer-groups/", { ioType: "bgppeergroup" }],
  ["device-bgp-sessions", "BGP sessions (device)", "Routing", "/api/routing/bgp-sessions/"],
  ["ospf-areas", "OSPF areas", "Routing", "/api/routing/ospf-areas/", { ioType: "ospfarea" }],
  ["bgp-instances", "BGP instances", "Routing", "/api/routing/bgp-instances/", { ioType: "bgpinstance" }],
  ["ospf-instances", "OSPF instances", "Routing", "/api/routing/ospf-instances/", { ioType: "ospfinstance" }],
  ["isis-instances", "IS-IS instances", "Routing", "/api/routing/isis-instances/", { ioType: "isisinstance" }],
  ["eigrp-instances", "EIGRP instances", "Routing", "/api/routing/eigrp-instances/", { ioType: "eigrpinstance" }],
  ["vteps", "VTEPs", "Routing", "/api/routing/vteps/", { ioType: "vtep" }],
  ["embedded-bgp-sessions", "BGP sessions (embedded)", "Routing", "/api/routing/bgp-sessions/"],
  ["embedded-static-routes", "Static routes (embedded)", "Routing", "/api/routing/static-routes/"],
  ["embedded-vteps", "VTEPs (embedded)", "Routing", "/api/routing/vteps/"],
  ["device-static-routes", "Device · Static routes", "Routing", "/api/routing/static-routes/", sub],
  ["policy-rules", "Policy rules", "Routing", "/api/routing/ip-rules/", { ioType: "policyrule" }],
  ["device-policy-rules", "Device · Policy rules", "Routing", "/api/routing/ip-rules/", sub],
  // A neighbour's families ride nested in the session or peer group.
  ["neighbor-afs", "BGP neighbour · Address families", "Routing", null, sub],
  // Rules ride nested in their list's detail payload, not a list of their own.
  ["prefix-list-rules", "Prefix list · Rules", "Routing", null, sub],
  ["community-list-rules", "Community list · Rules", "Routing", null, sub],
  ["as-path-list-rules", "AS-path list · Rules", "Routing", null, sub],
  ["routing-policy-rules", "Routing policy · Rules", "Routing", null, sub],
  ["ethernet-segment-interfaces", "Ethernet segment · Interfaces", "Routing", null, sub],

  // ─── VPN ───────────────────────────────────────────────────────────────
  ["l2vpns", "L2VPNs", "VPN", "/api/l2vpns/"],
  ["embedded-l2vpns", "L2VPNs (embedded)", "VPN", "/api/l2vpns/"],
  ["tunnels", "Tunnels", "VPN", "/api/tunnels/"],
  ["tunnel-groups", "Tunnel groups", "VPN", "/api/tunnel-groups/"],
  ["ipsec-profiles", "IPsec profiles", "VPN", "/api/ipsec-profiles/"],
  ["embedded-tunnels", "Tunnels (embedded)", "VPN", "/api/tunnels/", sub],

  // ─── Organization ──────────────────────────────────────────────────────
  ["sites", "Sites", "Organization", "/api/sites/", { ioType: "site" }],
  [
    "sites-overview",
    "Sites overview",
    "Organization",
    null,
    sub,
  ],
  // Devices and parts in one table: no one list's rows.
  ["site-equipment", "Site · Equipment", "Organization", null, sub],
  ["regions", "Regions", "Organization", "/api/regions/"],
  ["locations", "Locations", "Organization", "/api/locations/"],
  ["location-types", "Location types", "Organization", "/api/location-types/", { ioType: "locationtype" }],
  ["location-type-locations", "Location type · Locations", "Organization", "/api/locations/", sub],
  ["area-types", "Area types", "Organization", "/api/area-types/", { ioType: "areatype" }],
  ["building-materials", "Building materials", "Organization", "/api/building-materials/", { ioType: "buildingmaterial" }],
  ["rooms", "Rooms", "Organization", "/api/rooms/", { ioType: "room" }],
  ["embedded-rooms", "Rooms (embedded)", "Organization", "/api/rooms/", sub],
  ["tenants", "Tenants", "Organization", "/api/tenants/"],
  ["contacts", "Contacts", "Organization", "/api/contacts/"],
  ["contact-groups", "Contact groups", "Organization", "/api/contact-groups/"],
  ["contact-roles", "Contact roles", "Organization", "/api/contact-roles/"],
  ["site-locations-embedded", "Site · Locations", "Organization", "/api/locations/", sub],
  ["embedded-contacts", "Contacts (embedded)", "Organization", "/api/contacts/", sub],
  ["embedded-contact-groups", "Contact groups (embedded)", "Organization", "/api/contact-groups/", sub],

  // ─── DCIM ──────────────────────────────────────────────────────────────
  ["devices", "Devices", "DCIM", "/api/devices/", { ioType: "device" }],
  ["device-types", "Device types", "DCIM", "/api/device-types/", { ioType: "devicetype" }],
  ["device-roles", "Device roles", "DCIM", "/api/device-roles/", { ioType: "devicerole" }],
  ["manufacturers", "Manufacturers", "DCIM", "/api/manufacturers/", { ioType: "manufacturer" }],
  ["platforms", "Platforms", "DCIM", "/api/platforms/", { ioType: "platform" }],
  ["applications", "Applications", "Software & lifecycle", "/api/applications/", { ioType: "application" }],
  ["application-installs", "Application · Installed on", "Software & lifecycle", "/api/installed-software/", sub],
  ["application-eol-cycles", "Application · End-of-life cycles", "Software & lifecycle", null],
  ["device-vulnerabilities", "Device · Vulnerabilities", "Software & lifecycle", null, sub],
  ["vm-vulnerabilities", "Virtual machine · Vulnerabilities", "Software & lifecycle", null, sub],
  ["platform-vulnerabilities", "Platform · Vulnerabilities", "Software & lifecycle", null, sub],
  ["application-vulnerabilities", "Application · Vulnerabilities", "Software & lifecycle", null, sub],
  // Grouped and match rows of vulnerabilities/list_api.py, not a model list.
  ["vulnerabilities", "Vulnerabilities", "Software & lifecycle", null],
  ["vulnerability-matches", "Vulnerabilities · By object", "Software & lifecycle", null],
  ["vulnerability-affected", "Vulnerability · Affected", "Software & lifecycle", null, sub],
  // Exceptions carry nested refs, not flat list fields.
  ["vulnerability-exceptions", "Vulnerabilities · Exceptions", "Software & lifecycle", null],
  ["vulnerability-record-exceptions", "Vulnerability · Exceptions", "Software & lifecycle", null, sub],
  ["vulnerability-exception-matches", "Vulnerability exception · Covers", "Software & lifecycle", null, sub],
  ["vulnerability-mapping-suggestions", "Vulnerabilities · Suggest mappings", "Software & lifecycle", null, sub],
  ["vuln-sync-products", "Vulnerability browser sync", "Software & lifecycle", null, sub],
  ["application-children", "Application · Child applications", "Software & lifecycle", "/api/applications/", sub],
  ["application-groups", "Application groups", "Software & lifecycle", "/api/application-groups/", { ioType: "applicationgroup" }],
  ["application-group-members", "Application group · Applications", "Software & lifecycle", "/api/application-groups/", sub],
  ["application-group-hosts", "Application group · Hosts", "Software & lifecycle", "/api/application-group-assignments/", sub],
  ["application-groups-of-app", "Application · Groups", "Software & lifecycle", "/api/application-groups/", sub],
  ["device-profiles", "Device profiles", "DCIM", "/api/device-profiles/"],
  ["device-profile-assigned", "Device profile · Assigned objects", "DCIM", "/api/device-profile-assignments/", sub],
  ["device-profile-children", "Device profile · Children", "DCIM", "/api/device-profiles/", sub],
  ["installed-software", "Software", "Software & lifecycle", "/api/installed-software/", { ioType: "installedsoftware", settings: false }],
  ["application-flows", "Flows", "Software & lifecycle", "/api/application-flows/", { ioType: "applicationflow", settings: false }],
  ["application-flow-requirements", "Application · Requirements", "Software & lifecycle", "/api/application-flow-requirements/", sub],
  ["application-flow-requirement-flows", "Requirement · Flows", "Software & lifecycle", "/api/application-flows/", sub],
  ["support-contracts", "Support contracts", "Software & lifecycle", "/api/support-contracts/", { ioType: "supportcontract" }],
  ["support-contract-devices", "Support contract · Devices", "Software & lifecycle", "/api/devices/", sub],
  ["lifecycle", "Lifecycle", "Software & lifecycle", null],
  ["lifecycle-versions", "Lifecycle · Versions", "Software & lifecycle", null],
  ["windows-updates", "Windows updates", "Software & lifecycle", null],
  ["windows-update-hosts", "Windows update · Hosts", "Software & lifecycle", null, sub],
  ["program-hosts", "Program · Hosts", "Software & lifecycle", null, sub],
  ["eol-products", "End-of-life products", "Software & lifecycle", "/api/eol/custom-products/", { ioType: "eolproduct" }],
  ["eol-product-cycles", "End-of-life product · Cycles", "Software & lifecycle", null, sub],
  ["eol-product-applications", "End-of-life product · Applications", "Software & lifecycle", "/api/applications/", sub],
  ["platform-groups", "Platform groups", "DCIM", "/api/platform-groups/"],
  ["module-types", "Module types", "DCIM", "/api/module-types/"],
  ["pluggables", "Pluggables", "DCIM", null],
  ["pluggable-usage", "Pluggable · Usage", "DCIM", null, sub],
  ["transceivers", "Transceivers", "DCIM", null],
  ["installed-packs", "Installed packs", "DCIM", null],
  ["rack-part-usage", "Racks with this part", "DCIM", null],
  ["model-packs", "3D model packs", "DCIM", "/api/model-packs/"],
  ["model-pack-types", "3D model pack · Types", "DCIM", null, sub],
  ["model-pack-findings", "3D model pack · Checks", "DCIM", null, sub],
  ["model-pack-library", "Device library · Packs", "DCIM", null, sub],
  ["model-pack-library-devices", "Device library · Devices", "DCIM", null, sub],
  ["model-pack-parts", "3D model pack · Models", "DCIM", null, sub],
  ["virtual-chassis", "Virtual chassis", "DCIM", "/api/virtual-chassis/"],
  ["stations", "Stations", "DCIM", "/api/stations/"],
  ["station-slots", "Station slots", "DCIM", "/api/stations/", sub],
  ["io-devices", "I/O devices", "DCIM", "/api/io-devices/", sub],
  ["racks", "Racks", "DCIM", "/api/racks/", { ioType: "rack" }],
  ["rack-types", "Rack types", "DCIM", "/api/rack-types/"],
  ["rack-roles", "Rack roles", "DCIM", "/api/rack-roles/", { ioType: "rackrole" }],
  ["embedded-racks", "Racks (embedded)", "DCIM", "/api/racks/"],
  ["cabinets", "Cabinets", "DCIM", "/api/cabinets/", { ioType: "cabinet" }],
  ["cabinet-types", "Cabinet types", "DCIM", "/api/cabinet-types/", { ioType: "cabinettype" }],
  ["cabinet-roles", "Cabinet roles", "DCIM", "/api/cabinet-roles/", { ioType: "cabinetrole" }],
  ["embedded-cabinets", "Cabinets (embedded)", "DCIM", "/api/cabinets/", sub],
  ["interfaces", "Interfaces", "DCIM", "/api/interfaces/", { ioType: "interface" }],
  ["cable-types", "Cable types", "DCIM", "/api/cable-types/", { ioType: "cabletype" }],
  ["tray-types", "Tray types", "DCIM", "/api/tray-types/", { ioType: "traytype" }],
  ["cables", "Cables", "DCIM", "/api/cables/", { ioType: "cable" }],
  ["cable-managers", "Cable managers", "DCIM", "/api/cable-managers/"],
  ["cable-manager-models", "Cable manager models", "DCIM", null],
  ["cable-trays", "Cable trays", "DCIM", "/api/floor-plan-trays/", { ioType: "floorplantray" }],
  ["tray-type-trays", "Tray type · Trays", "DCIM", "/api/floor-plan-trays/", sub],
  ["device-dependencies", "Dependencies", "DCIM", "/api/device-dependencies/", { ioType: "devicedependency" }],
  ["dependency-media", "Dependency media", "DCIM", "/api/dependency-media/", { ioType: "dependencymedium" }],
  ["medium-dependencies", "Medium · Dependencies", "DCIM", "/api/device-dependencies/", sub],
  ["dependency-proposals", "Suggested dependencies", "DCIM", null],
  ["fiber-cables", "Fibre cables", "DCIM", "/api/cables/"],
  ["port-reservations", "Port reservations", "DCIM", "/api/port-reservations/"],
  ["port-utilization", "Port utilization", "DCIM", null],
  ["floor-plan-stacks", "Floor plans", "DCIM", "/api/floor-plan-stacks/"],
  ["embedded-floor-plan-stacks", "Site · Floor plans", "DCIM", "/api/floor-plan-stacks/", sub],
  ["floor-tile-types", "Floor tile types", "DCIM", "/api/floor-tile-types/"],
  ["embedded-devices", "Devices (embedded)", "DCIM", "/api/devices/", sub],
  ["platform-off-target-devices", "Platform · Devices off target", "DCIM", "/api/devices/", sub],
  ["embedded-device-types", "Device types (embedded)", "DCIM", "/api/device-types/", sub],
  ["embedded-support-contracts", "Support contracts (embedded)", "Software & lifecycle", "/api/support-contracts/", sub],
  ["embedded-cables", "Cables (embedded)", "DCIM", "/api/cables/", sub],
  ["rack-type-racks", "Rack type · Racks", "DCIM", "/api/racks/", sub],
  ["device-interfaces", "Device · Interfaces", "DCIM", "/api/interfaces/", sub],
  ["device-console-ports", "Device · Console ports", "DCIM", "/api/console-ports/", sub],
  ["device-console-server-ports", "Device · Console server ports", "DCIM", "/api/console-server-ports/", sub],
  ["device-power-ports", "Device · Power ports", "DCIM", "/api/power-ports/", sub],
  ["device-power-outlets", "Device · Power outlets", "DCIM", "/api/power-outlets/", sub],
  ["device-cooling-intakes", "Device · Cooling intakes", "DCIM", "/api/cooling-intakes/", sub],
  ["device-cooling-outflows", "Device · Cooling outflows", "DCIM", "/api/cooling-outflows/", sub],
  ["device-front-ports", "Device · Front ports", "DCIM", "/api/front-ports/", sub],
  ["device-rear-ports", "Device · Rear ports", "DCIM", "/api/rear-ports/", sub],
  ["device-inventory", "Device · Inventory", "DCIM", "/api/inventory-items/", sub],
  ["inventory", "Inventory", "DCIM", "/api/inventory/"],
  ["inventory-stock", "Inventory · In stock", "DCIM", "/api/inventory/", sub],
  ["inventory-counts", "Inventory · Counts", "DCIM", null, sub],
  ["floorplan-racks", "Floor plan · Racks", "DCIM", "/api/racks/", sub],

  // ─── Power & circuits ──────────────────────────────────────────────────
  ["power-panels", "Power panels", "Power", "/api/power-panels/"],
  ["power-feeds", "Power feeds", "Power", "/api/power-feeds/"],
  ["embedded-power-feeds", "Power feeds (embedded)", "Power", "/api/power-feeds/", sub],
  ["cooling-sources", "Cooling sources", "Power", "/api/cooling-sources/"],
  ["cooling-feeds", "Cooling feeds", "Power", "/api/cooling-feeds/"],
  ["embedded-cooling-feeds", "Cooling feeds (embedded)", "Power", "/api/cooling-feeds/", sub],
  ["circuits", "Circuits", "Circuits", "/api/circuits/"],
  ["circuit-types", "Circuit types", "Circuits", "/api/circuit-types/"],
  ["providers", "Providers", "Circuits", "/api/providers/"],
  ["provider-networks", "Provider networks", "Circuits", "/api/provider-networks/"],
  ["embedded-circuits", "Circuits (embedded)", "Circuits", "/api/circuits/", sub],

  // ─── Wireless ──────────────────────────────────────────────────────────
  ["wireless-lans", "Wireless LANs", "Wireless", "/api/wireless-lans/"],
  ["wireless-lan-groups", "Wireless LAN groups", "Wireless", "/api/wireless-lan-groups/"],
  ["embedded-wireless-lans", "Wireless LANs (embedded)", "Wireless", "/api/wireless-lans/", sub],

  // ─── Virtualization ────────────────────────────────────────────────────
  ["virtual-machines", "Virtual machines", "Virtualization", "/api/virtual-machines/", { ioType: "virtualmachine" }],
  ["clusters", "Clusters", "Virtualization", "/api/clusters/", { ioType: "cluster" }],
  ["cluster-types", "Cluster types", "Virtualization", "/api/cluster-types/", { ioType: "clustertype" }],
  ["cluster-groups", "Cluster groups", "Virtualization", "/api/cluster-groups/", { ioType: "clustergroup" }],
  ["vm-groups", "VM groups", "Virtualization", "/api/vm-groups/", { ioType: "virtualmachinegroup" }],
  ["embedded-vm-groups", "VM groups (embedded)", "Virtualization", "/api/vm-groups/", sub],
  ["platform-off-target-vms", "Platform · Virtual machines off target", "Virtualization", "/api/virtual-machines/", sub],
  ["embedded-vms", "Virtual machines (embedded)", "Virtualization", "/api/virtual-machines/", sub],
  ["virtual-switches", "Virtual switches", "Virtualization", "/api/virtual-switches/"],
  ["embedded-clusters", "Clusters (embedded)", "Virtualization", "/api/clusters/"],
  ["cluster-devices", "Cluster · Devices", "Virtualization", "/api/devices/", sub],
  ["switch-networks", "Virtual switch · Networks", "Virtualization", "/api/virt-networks/", sub],
  ["vm-disks-embedded", "VM · Disks", "Virtualization", null, sub],
  ["vm-snmp-arp", "VM · SNMP ARP", "Virtualization", null, sub],
  ["vm-snmp-interfaces", "VM · SNMP interfaces", "Virtualization", null, sub],

  // ─── Customize ─────────────────────────────────────────────────────────
  ["tags", "Tags", "Customize", "/api/tags/"],
  ["custom-fields", "Custom fields", "Customize", "/api/custom-fields/"],
  ["custom-field-groups", "Custom field groups", "Customize", "/api/custom-field-groups/"],
  ["sensitivity-labels", "Sensitivity labels", "Customize", "/api/sensitivity-labels/", { ioType: "sensitivitylabel" }],
  ["saved-filters", "Saved views", "Customize", "/api/saved-filters/"],
  ["export-templates", "Export templates", "Customize", "/api/export-templates/"],
  ["label-templates", "Label templates", "Customize", "/api/label-templates/"],
  ["text-versions", "Template · Versions", "Customize", null, sub],
  ["config-contexts", "Config contexts", "Customize", "/api/config-contexts/"],
  ["dashboards", "Dashboards", "Customize", "/api/dashboards/"],
  ["topology-views", "Topology views", "Customize", null],

  // ─── Governance & access ───────────────────────────────────────────────
  ["audit-log", "Audit log", "Governance", "/api/changelog/"],
  // Two lists in one.
  ["rules", "Rules", "Governance", null],
  ["compliance-violations", "Compliance violations", "Governance", null],
  ["compliance-top-offenders", "Compliance top offenders", "Governance", null],
  ["users", "Users", "Access", "/api/users/"],
  ["groups", "Groups", "Access", "/api/groups/"],
  ["permissions", "Permissions", "Access", "/api/object-permissions/"],

  // ─── Monitoring ────────────────────────────────────────────────────────
  ["alerts", "Alerts", "Monitoring", null],
  ["root-causes", "Root causes", "Monitoring", null],
  ["monitoring-history", "Monitoring history", "Monitoring", null],
  ["monitoring-checks", "Monitoring checks", "Monitoring", null],
  ["monitored-addresses", "Monitored addresses", "Monitoring", null, sub],
  ["monitoring-engines", "Monitoring engines", "Monitoring", "/api/monitoring/engines/"],
  ["alert-rules", "Alert rules", "Monitoring", "/api/monitoring/alert-rules/", { ioType: "alertrule" }],
  ["channels", "Channels", "Monitoring", "/api/monitoring/channels/", { ioType: "notificationchannel" }],
  ["silences", "Silences", "Monitoring", "/api/monitoring/silences/", { ioType: "silence" }],
  ["check-templates", "Check templates", "Monitoring", "/api/monitoring/templates/"],
  ["maintenance-events", "Maintenance", "Monitoring", "/api/monitoring/maintenance-events/"],
  ["watched-endpoints", "Watched endpoints", "Monitoring", "/api/monitoring/watched-endpoints/"],
  ["shared-credentials", "Shared logins", "Monitoring", "/api/monitoring/shared-credentials/"],
  ["shared-login-hosts", "Shared login · Hosts", "Monitoring", null, sub],
  ["connect-protocols", "Connect protocols", "DCIM", "/api/monitoring/connect-protocols/"],
  ["snmp-profiles", "SNMP profiles", "Monitoring", "/api/monitoring/snmp-profiles/"],
  ["snmp-sensors", "SNMP sensors", "Monitoring", "/api/monitoring/snmp-sensors/"],
  ["certificates", "Certificates", "Monitoring", "/api/monitoring/certificates/"],
  ["certificate-requests", "Certificate requests", "Monitoring", "/api/monitoring/certificate-requests/"],
  ["certificate-issuers", "Certificate authorities", "Monitoring", "/api/monitoring/issuers/"],
  ["certificate-assignments", "Certificate · Assignments", "Monitoring", "/api/monitoring/certificate-assignments/", sub],
  ["certificate-bindings", "Certificate · Bindings", "Monitoring", "/api/monitoring/certificate-bindings/", sub],
  ["oncall-teams", "On-call teams", "Organization", "/api/oncall/teams/"],
  ["oncall-problems", "On-call · Open problems", "Organization", null, sub],
  ["oncall-alerts", "On-call · Open alerts", "Organization", null, sub],
  ["problems", "Problems", "Organization", null],
  ["problems-uncovered", "Problems · Not covered", "Organization", null, sub],
  ["sla-agreements", "SLA agreements", "Monitoring", "/api/monitoring/sla-agreements/"],
  ["sla-members", "SLA · Members", "Monitoring", "/api/monitoring/sla-members/", sub],
  ["sla-exclusions", "SLA · Exclusions", "Monitoring", "/api/monitoring/sla-exclusions/", sub],
  ["sla-incidents", "SLA · Incidents", "Monitoring", null, sub],
  ["sla-template-agreements", "SLA template · Agreements", "Monitoring", null, sub],
  ["port-utilization-rules", "Port utilization rules", "Monitoring", "/api/monitoring/port-utilization-rules/"],
  ["subscriptions", "Subscriptions", "Monitoring", "/api/monitoring/subscriptions/"],
  ["my-subscriptions", "My subscriptions", "Monitoring", null],
  // Policy rows are per-object bindings computed for the page, not a list.
  ["monitoring-config-prefixes", "Monitoring config · Prefixes", "Monitoring", null],
  ["monitoring-config-devices", "Monitoring config · Devices", "Monitoring", null],
  ["monitoring-config-device-types", "Monitoring config · Device types", "Monitoring", null],
  ["monitoring-config-device-roles", "Monitoring config · Device roles", "Monitoring", null],
  ["monitoring-config-platforms", "Monitoring config · Platforms", "Monitoring", null],
  ["monitoring-config-sites", "Monitoring config · Sites", "Monitoring", null],
  ["monitoring-config-regions", "Monitoring config · Regions", "Monitoring", null],
  ["monitoring-config-profiles", "Monitoring config · Profiles", "Monitoring", null],
  ["monitoring-config-prefix-deny", "Monitoring config · Prefix deny", "Monitoring", null],

  // ─── Integrations ──────────────────────────────────────────────────────
  ["scripts", "Scripts", "Integrations", "/api/scripts/"],
  ["script-runs", "Script runs", "Integrations", "/api/scripts/runs/"],
  ["webhooks", "Webhooks", "Integrations", "/api/webhooks/", { ioType: "webhook" }],
  ["automation-targets", "Automation targets", "Integrations", "/api/automation-targets/", { ioType: "automationtarget" }],
  ["deploy-runs", "Deploy runs", "Integrations", "/api/deploy-runs/"],
  ["embedded-deploy-runs", "Deploy runs (embedded)", "Integrations", "/api/deploy-runs/", sub],
  ["prefix-renumber-changes", "Renumber: changes", "IPAM", "/api/prefixes/", sub],
  ["prefix-renumber-unchanged", "Renumber: left unchanged", "IPAM", "/api/prefixes/", sub],
  ["prefix-plan-preview", "Plan subnets: preview", "IPAM", null, sub],
  ["deploy-pipelines", "Pipelines", "Integrations", "/api/deploy-pipelines/"],
  ["deploy-pipeline-runs", "Pipeline runs", "Integrations", "/api/deploy-pipeline-runs/"],
  ["deploy-pipeline-runs-of-pipeline", "Pipeline runs (embedded)", "Integrations", "/api/deploy-pipeline-runs/", sub],
  ["network-plan-create", "Network plan: VNets to create", "Integrations", "/api/virtualization-sources/", sub],
  ["network-plan-nics", "Network plan: NICs", "Integrations", "/api/virtualization-sources/", sub],
  ["network-plan-unused", "Network plan: Unused VNets", "Integrations", "/api/virtualization-sources/", sub],
  ["network-plan-duplicates", "Network plan: Duplicates", "Integrations", "/api/virtualization-sources/", sub],
  ["network-plan-issues", "Network plan: Issues", "Integrations", "/api/virtualization-sources/", sub],
  ["config-drift", "Config drift", "Integrations", "/api/config-states/"],
  ["snmp-drift", "SNMP drift", "Integrations", null],
  ["windows-servers", "Windows servers", "Integrations", "/api/windows-connections/"],
  ["dhcp-scopes-all", "DHCP scopes", "Integrations", "/api/dhcp-scopes/"],
  ["dhcp-reservations-all", "DHCP reservations", "Integrations", "/api/dhcp-reservations/"],
  ["dhcp-leases-all", "DHCP leases", "Integrations", "/api/dhcp-leases/"],
  ["dhcp-scopes", "Windows server · DHCP scopes", "Integrations", "/api/dhcp-scopes/", sub],
  ["dhcp-reservations", "Windows server · DHCP reservations", "Integrations", "/api/dhcp-reservations/", sub],
  ["dhcp-leases", "Windows server · DHCP leases", "Integrations", "/api/dhcp-leases/", sub],
  ["dns-zones-all", "DNS zones", "Integrations", "/api/dns-zones/"],
  ["dns-records-all", "DNS records", "Integrations", "/api/dns-records/"],
  ["dns-zones", "Windows server, Azure · DNS zones", "Integrations", "/api/dns-zones/", sub],
  ["dns-drifts", "Windows server, Azure · DNS drift", "Integrations", "/api/dns-drifts/", sub],
  ["virtualization-sources", "Virtualization sources", "Integrations", "/api/virtualization-sources/"],
  ["source-hosts", "Virtualization source · Hosts", "Integrations", "/api/devices/", sub],
  ["source-vms", "Virtualization source · VMs", "Integrations", "/api/virtual-machines/", sub],
  ["placement-rules", "Virtualization source · Placement rules", "Integrations", "/api/virt-placement-rules/", sub],
  ["virt-sync-log", "Virtualization source · Sync log", "Integrations", null, sub],
  ["virt-changes", "Virtualization changes", "Integrations", "/api/virt-changes/", sub],
  ["datalix-services", "Datalix · Services", "Integrations", null, sub],
  ["azure-subscriptions", "Azure · Subscriptions", "Integrations", null, sub],
  ["azure-networks", "Azure · Virtual networks", "Integrations", "/api/virt-networks/", sub],
  ["zabbix-links", "Zabbix · Linked hosts", "Integrations", "/api/zabbix/links/"],
  ["zabbix-maintenance", "Zabbix · Maintenance", "Integrations", "/api/zabbix/maintenance/"],
  ["zabbix-adoption-rules", "Zabbix · Adoption rules", "Integrations", "/api/zabbix/adoption-rules/"],
  ["zabbix-provision-rules", "Zabbix · Template rules", "Integrations", "/api/zabbix/template-rules/"],
  ["zabbix-scope", "Zabbix · Scope", "Integrations", null],
  ["prtg-links", "PRTG · Linked devices", "Integrations", "/api/prtg/links/"],
  ["prtg-changes", "PRTG · Review queue", "Integrations", "/api/prtg/changes/"],
  ["prtg-alarms", "PRTG · Alarms", "Integrations", "/api/prtg/sensors/"],
  ["prtg-sensors", "PRTG · Sensors", "Integrations", "/api/prtg/sensors/"],
  ["prtg-adoption-rules", "PRTG · Adoption rules", "Integrations", "/api/prtg/adoption-rules/"],
  ["prtg-policies", "PRTG · Policies", "Integrations", "/api/prtg/policies/"],
  ["prtg-profiles", "PRTG · Sensor profiles", "Integrations", "/api/prtg/profiles/"],
  ["prtg-policy-matches", "PRTG · Policy matches", "Integrations", null, sub],
  ["prtg-credentials", "PRTG · Credentials", "Integrations", "/api/prtg/credentials/"],
  ["prtg-retire-rules", "PRTG · Retirement rules", "Integrations", "/api/prtg/retire-rules/"],
  ["oxidized-links", "Oxidized · Linked nodes", "Integrations", "/api/oxidized/links/"],
  ["servicenow-connections", "ServiceNow connections", "Integrations", "/api/servicenow-connections/"],
  ["servicenow-tables", "ServiceNow · Table access", "Integrations", null, sub],
  ["servicenow-columns", "ServiceNow · Columns", "Integrations", null, sub],
  ["servicenow-changes", "ServiceNow · Review", "Integrations", null, sub],
  ["servicenow-links", "ServiceNow · Linked records", "Integrations", null, sub],
  ["servicenow-field-map", "ServiceNow · Field map", "Integrations", null, sub],
  ["servicenow-field-plan", "ServiceNow · Custom fields", "Integrations", null, sub],
  ["servicenow-models", "ServiceNow · Unmatched models", "Integrations", null, sub],
  ["servicenow-locations", "ServiceNow setup · Sites", "Integrations", null, sub],
  ["servicenow-preview", "ServiceNow setup · Preview", "Integrations", null, sub],
  ["servicenow-unmatched", "ServiceNow setup · Could not match", "Integrations", null, sub],
  ["servicenow-runs", "ServiceNow · Runs", "Integrations", null, sub],
  ["catalyst-connections", "Catalyst Center connections", "Integrations", "/api/catalyst-connections/"],
  ["catalyst-checks", "Catalyst Center · Access", "Integrations", null, sub],
  ["catalyst-changes", "Catalyst Center · Review", "Integrations", null, sub],
  ["catalyst-links", "Catalyst Center · Linked devices", "Integrations", null, sub],
  ["catalyst-models", "Catalyst Center · Unmatched models", "Integrations", null, sub],
  ["catalyst-places", "Catalyst Center setup · Sites", "Integrations", null, sub],
  ["catalyst-preview", "Catalyst Center setup · Preview", "Integrations", null, sub],
  ["catalyst-runs", "Catalyst Center · Runs", "Integrations", null, sub],
  ["oxidized-unmatched", "Oxidized · Unmatched nodes", "Integrations", null],
  // Discovery (#451 B2): nested refs and counts, not flat list fields.
  ["inventory-profiles", "Discovery · Inventory profiles", "Integrations", null],
  ["inventory-runs", "Discovery · Runs", "Integrations", null, sub],
  ["inventory-recent-runs", "Discovery · Recent runs", "Integrations", null, sub],
  ["inventory-run-hosts", "Discovery run · Hosts", "Integrations", null, sub],
  ["inventory-scope-hosts", "Inventory profile · Hosts", "Integrations", null, sub],
  ["inventory-host-keys", "Discovery · Host keys to review", "Integrations", null, sub],
  // Service scan (#451 B3): computed proposals and nested evidence.
  ["discovery-findings", "Discovery · Findings", "Integrations", null],
  ["discovery-accepted", "Discovery · Accepted findings", "Integrations", null],
  ["discovery-services", "Discovery · Open ports", "Integrations", null],
  ["device-packages", "Device · Packages", "Software & lifecycle", null, sub],
  ["vm-packages", "Virtual machine · Packages", "Software & lifecycle", null, sub],
  ["device-updates", "Device · Updates", "Software & lifecycle", null, sub],
  ["vm-updates", "Virtual machine · Updates", "Software & lifecycle", null, sub],

  // ─── Planning & system ─────────────────────────────────────────────────
  ["planning-boards", "Boards", "Planning", "/api/planning/boards/"],
  ["deliveries", "Deliveries", "Planning", "/api/deliveries/"],
  ["blueprints", "Blueprints", "Planning", "/api/blueprints/"],
  ["blueprint-deployments", "Blueprint deployments", "Planning", "/api/blueprint-deployments/"],
  ["change-sets", "Change sets", "Planning", "/api/change-sets/"],
  ["blueprint-deployments-of-blueprint", "Blueprint · Deployments", "Planning", null, sub],
  // Rows of four kinds, not one list's fields.
  ["planned", "Planned", "Planning", null],
  ["object-planned", "Object · Planning", "Planning", null, sub],
  ["site-planned", "Site · Planning", "Planning", null, sub],
  ["person-change-sets", "Person · Change sets", "Planning", "/api/change-sets/", sub],
  ["person-work", "Person · Work", "Planning", null, sub],
  ["person-deployments", "Person · Blueprints", "Planning", "/api/blueprint-deployments/", sub],
  ["person-activity", "Person · Activity", "Planning", null, sub],
  ["task-statuses", "Task statuses", "Planning", "/api/planning/statuses/", sub],
  ["jobs", "Jobs", "System", null],
  ["job-workers", "Workers", "System", null],
  ["periodic-jobs", "Scheduled jobs", "System", null],
  ["backups", "Backups", "System", "/api/backups/"],
  ["layout-presets", "Layout presets", "System", null, sub],
]

export const REGISTERED_TABLES: TableMeta[] = ROWS.map(
  ([id, label, area, api, extra]) => ({ id, label, area, api, ...extra })
)

/** The tables the Preferences and Table defaults pages list. */
export const TABLES: TableMeta[] = REGISTERED_TABLES.filter(
  (t) => t.settings !== false
)

const BY_ID = new Map(REGISTERED_TABLES.map((t) => [t.id, t]))

export function tableMeta(id: string | undefined): TableMeta | undefined {
  return id ? BY_ID.get(id) : undefined
}

export function tableLabel(id: string): string {
  return BY_ID.get(id)?.label ?? id
}

/** The list endpoint a registered table's rows come from, or null. */
export function tableApi(tableId: string | undefined): string | null {
  return tableMeta(tableId)?.api ?? null
}

export function ioTypeFor(tableId: string | undefined): string | undefined {
  return tableMeta(tableId)?.ioType
}
