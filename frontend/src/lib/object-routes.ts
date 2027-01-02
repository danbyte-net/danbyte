// Audited object types (`app.model` labels, mirroring AUDITED_MODELS in
// audit/apps.py) → the SPA detail route, so the audit log and the changelog
// detail page can deep-link back to the object that changed. Only models with
// a `$id` detail route are listed; anything else renders as plain text.
export const OBJECT_DETAIL_ROUTES: Record<string, string> = {
  "api.aggregate": "/aggregates/$id",
  "api.asn": "/asns/$id",
  "api.cabinet": "/cabinets/$id",
  "api.cabinetrole": "/cabinet-roles/$id",
  "api.cabinettype": "/cabinet-types/$id",
  "api.cable": "/cables/$id",
  "api.cabletype": "/cable-types/$id",
  "api.traytype": "/tray-types/$id",
  "api.floorplantray": "/cable-trays/$id",
  "api.circuit": "/circuits/$id",
  "api.circuittype": "/circuit-types/$id",
  "api.cluster": "/clusters/$id",
  "api.clustergroup": "/cluster-groups/$id",
  "api.clustertype": "/cluster-types/$id",
  "api.configbundle": "/config-bundles/$id",
  "api.configcontext": "/config-contexts/$id",
  "api.contact": "/contacts/$id",
  "api.contactgroup": "/contact-groups/$id",
  "api.contactrole": "/contact-roles/$id",
  "api.device": "/devices/$id",
  "api.devicerole": "/device-roles/$id",
  "api.devicetype": "/device-types/$id",
  "api.exporttemplate": "/export-templates/$id",
  "api.fhrpgroup": "/fhrp-groups/$id",
  "api.floorplan": "/floorplans/$id",
  "api.floorplanstack": "/floorplans/stacks/$id",
  "api.floortiletype": "/floor-tile-types/$id",
  "api.interface": "/interfaces/$id",
  "api.ipaddress": "/ips/$id",
  "api.iprange": "/ip-ranges/$id",
  "api.iprole": "/ip-roles/$id",
  "api.prefixrole": "/prefix-roles/$id",
  "api.ipsecprofile": "/ipsec-profiles/$id",
  "routing.prefixlist": "/prefix-lists/$id",
  "routing.community": "/communities/$id",
  "routing.bfdprofile": "/bfd-profiles/$id",
  "routing.rpkicache": "/rpki-caches/$id",
  "routing.roa": "/roas/$id",
  "routing.ethernetsegment": "/ethernet-segments/$id",
  "routing.communitylist": "/community-lists/$id",
  "routing.aspathlist": "/as-path-lists/$id",
  "routing.routingpolicy": "/routing-policies/$id",
  "routing.routingkeychain": "/routing-keychains/$id",
  "routing.staticroute": "/static-routes/$id",
  "routing.bgpsession": "/bgp-sessions/$id",
  "routing.bgppeergroup": "/bgp-peer-groups/$id",
  "routing.ospfarea": "/ospf-areas/$id",
  // Renamed model: rows written as api.IPStatus predate api.Status.
  "api.ipstatus": "/statuses/$id",
  "api.l2vpn": "/l2vpns/$id",
  "api.location": "/locations/$id",
  "api.locationtype": "/location-types/$id",
  "api.areatype": "/area-types/$id",
  "api.buildingmaterial": "/building-materials/$id",
  "api.sensitivitylabel": "/sensitivity-labels/$id",
  "api.room": "/rooms/$id",
  "api.manufacturer": "/manufacturers/$id",
  "api.modelpack": "/device-library/packs/$id",
  "api.moduletype": "/module-types/$id",
  "api.platform": "/platforms/$id",
  "api.application": "/applications/$id",
  "api.applicationgroup": "/application-groups/$id",
  "profiles.deviceprofile": "/device-profiles/$id",
  "blueprints.blueprint": "/blueprints/$id",
  "blueprints.blueprintdeployment": "/blueprint-deployments/$id",
  "api.platformgroup": "/platform-groups/$id",
  "api.powerfeed": "/power-feeds/$id",
  "api.powerpanel": "/power-panels/$id",
  "api.coolingsource": "/cooling-sources/$id",
  "api.coolingfeed": "/cooling-feeds/$id",
  "api.prefix": "/prefixes/$id",
  "api.provider": "/providers/$id",
  "api.providernetwork": "/provider-networks/$id",
  "api.rack": "/racks/$id",
  "api.supportcontract": "/support-contracts/$id",
  "api.rackrole": "/rack-roles/$id",
  "api.racktype": "/rack-types/$id",
  "api.region": "/regions/$id",
  "api.rir": "/rirs/$id",
  "api.routetarget": "/route-targets/$id",
  "api.service": "/services/$id",
  "api.servicetemplate": "/service-templates/$id",
  "api.site": "/sites/$id",
  "api.station": "/stations/$id",
  "api.iosystem": "/io-systems/$id",
  "api.status": "/statuses/$id",
  "api.tunnel": "/tunnels/$id",
  "api.tunnelgroup": "/tunnel-groups/$id",
  "api.virtualchassis": "/virtual-chassis/$id",
  "api.virtualmachine": "/virtual-machines/$id",
  "api.virtualmachinegroup": "/vm-groups/$id",
  "api.virtualswitch": "/virtual-switches/$id",
  "api.vlan": "/vlans/$id",
  "api.vlangroup": "/vlan-groups/$id",
  "api.vrf": "/vrfs/$id",
  "api.wirelesslan": "/wireless-lans/$id",
  "api.wirelesslangroup": "/wireless-lan-groups/$id",
  "api.zone": "/zones/$id",
  "compliance.compliancerule": "/compliance-rules/$id",
  "compliance.eolproduct": "/eol-products/$id",
  "core.tag": "/tags/$id",
  "compliance.tagrule": "/tag-rules/$id",
  "core.tenant": "/tenants/$id",
  "customization.customfield": "/custom-fields/$id",
  "customization.customfieldgroup": "/custom-field-groups/$id",
  "integrations.automationtarget": "/automation-targets/$id",
  "integrations.catalystconnection": "/catalyst/$id",
  "integrations.deployrun": "/deploy-runs/$id",
  "integrations.dnszone": "/dns-zones/$id",
  "integrations.servicenowconnection": "/servicenow/$id",
  "integrations.virtualizationsource": "/virtualization-sources/$id",
  "integrations.windowsserverconnection": "/windows-servers/$id",
  "monitoring.certificate": "/certificates/$id",
  "monitoring.sharedcredential": "/device-access/$id",
  "monitoring.certificaterequest": "/certificate-requests/$id",
  "scripting.script": "/scripts/$id",
}

// Audited types with no $id detail page but a list page that shows them -
// the change log links there instead of rendering plain text.
export const OBJECT_LIST_ROUTES: Record<string, string> = {
  "api.portreservation": "/port-reservations",
}

/** List-page fallback for an audited type without a detail route. */
export function objectListRoute(objectType: string): string | undefined {
  return OBJECT_LIST_ROUTES[objectType]
}

/** Detail route for an audited object type, or undefined when it has none
 * (or the object was deleted - callers should skip the link on deletes). */
export function objectDetailRoute(objectType: string): string | undefined {
  return OBJECT_DETAIL_ROUTES[objectType]
}

// Users, groups and permissions open in their form, with the log beside it.
const ACCESS_PAGES: Record<string, string> = {
  "auth.user": "/users/$id/edit",
  "auth.group": "/groups/$id/edit",
  "auth_api.objectpermission": "/permissions/$id/edit",
}

/** Where a change log entry links to: the object's page, or its form for one
 * that has no page. */
export function changeLogRoute(objectType: string): string | undefined {
  return objectDetailRoute(objectType) ?? ACCESS_PAGES[objectType]
}

// Old labels kept above only so old change-log rows still link; a page is
// never one of them (the status page is api.status, #553).
const LEGACY_LABELS = new Set(["api.ipstatus"])

// Saved right away or by Danbyte itself, and never planned: no Planning tab.
const NOT_PLANNED = new Set(["compliance.tagrule", "integrations.deployrun"])

/** `/devices/<uuid>` → `{ objectType: "api.device", id }`, by inverting the
 * detail-route table. Null on anything that isn't an object detail page. */
export function objectForPath(
  pathname: string
): { objectType: string; id: string } | null {
  const m = pathname.match(/^\/([a-z-]+)\/([0-9a-fA-F-]{36})\/?$/)
  if (!m) return null
  const route = `/${m[1]}/$id`
  for (const [label, to] of Object.entries(OBJECT_DETAIL_ROUTES)) {
    if (to === route && !LEGACY_LABELS.has(label) && !NOT_PLANNED.has(label))
      return { objectType: label, id: m[2] }
  }
  return null
}

// Types with an edit page but no audited detail route above.
const EDIT_ROUTES: Record<string, string> = {
  "monitoring.alertrule": "/alert-rules/$id",
  "monitoring.notificationchannel": "/channels/$id",
  "monitoring.maintenanceevent": "/maintenance/$id",
  "monitoring.silence": "/silences/$id",
  "oncall.oncallteam": "/on-call/$id",
  "problems.problem": "/problems/$id",
  "problems.problemrule": "/problems/rules/$id",
  "monitoring.slaagreement": "/monitoring/sla/$id",
  "monitoring.slatemplate": "/monitoring/sla/templates/$id",
  "api.dependencymedium": "/dependency-media/$id",
  "api.accessorytype": "/pluggables/$id",
  "api.natrule": "/nat-rules/$id",
  "routing.policyrule": "/policy-rules/$id",
  "integrations.deploypipeline": "/pipelines/$id",
  "integrations.webhook": "/webhooks/$id",
  "auth.user": "/users/$id",
  "auth.group": "/groups/$id",
  "auth_api.objectpermission": "/permissions/$id",
}

const PAGE_TYPES = new Map(
  [...Object.entries(OBJECT_DETAIL_ROUTES), ...Object.entries(EDIT_ROUTES)]
    .filter(([label]) => !LEGACY_LABELS.has(label))
    .map(([label, to]) => [to, label])
)

/** The object a detail or edit page is about, for presence: `/tags/7/edit`
 * → `{ objectType: "core.tag", id: "7", editing: true }`. Null elsewhere. */
export function pageObject(
  pathname: string
): { objectType: string; id: string; editing: boolean } | null {
  const m = pathname.match(/^(\/.+?)\/([^/]+?)(\/edit)?\/?$/)
  if (!m || m[2] === "new") return null
  const objectType = PAGE_TYPES.get(`${m[1]}/$id`)
  if (!objectType) return null
  return { objectType, id: decodeURIComponent(m[2]), editing: !!m[3] }
}

// List pages whose rows are not a detail route's type, or come from several.
const LIST_TYPES: Record<string, string[]> = {
  "/macs": ["interface"],
  "/inventory": ["inventoryitem"],
  "/lifecycle": ["device"],
  "/port-utilization": ["device"],
  "/alerts": ["ipaddress"],
  "/monitoring/checks": ["ipaddress"],
  "/change-log": ["device"],
  "/audit-log": ["device"],
  "/cables": ["cable"],
  "/config-drift": ["device"],
  "/vulnerabilities": ["device"],
  "/windows-updates": ["device"],
  "/racks/elevations": ["rack"],
  "/dhcp-scopes": ["dhcpscope"],
  "/dhcp-reservations": ["dhcpreservation"],
  "/dhcp-leases": ["dhcplease"],
  "/virtual-switches": ["virtualswitch"],
  "/floorplans": ["floorplanstack"],
}

/** The object types (RBAC slugs) a list page shows: `/devices` → device. */
export function typesForPath(pathname: string): string[] {
  const path = pathname.replace(/\/+$/, "") || "/"
  if (Object.hasOwn(LIST_TYPES, path)) return LIST_TYPES[path]
  return Object.entries(OBJECT_DETAIL_ROUTES)
    .filter(([label, to]) => to === `${path}/$id` && !LEGACY_LABELS.has(label))
    .map(([label]) => label.split(".")[1])
}
