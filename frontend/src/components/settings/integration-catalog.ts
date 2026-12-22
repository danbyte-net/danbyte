import type { QueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"

/**
 * The integration catalog: one card per switch on Settings → Integrations,
 * also offered by the setup wizard's Integrations step. Both write through
 * {@link putIntegrationSettings}, the tenant-admin `PUT
 * /api/integrations/settings/` (integrations/connections_api.py).
 */
export type IntegrationSettings = {
  dhcp_sync_enabled: boolean
  dns_sync_enabled: boolean
  virt_proxmox_enabled: boolean
  virt_vcenter_enabled: boolean
  virt_vcloud_enabled: boolean
  virt_datalix_enabled: boolean
  ai_access_enabled: boolean
  ai_writes_enabled: boolean
  ai_chat_enabled: boolean
  zabbix_enabled: boolean
  prtg_enabled: boolean
  oxidized_enabled: boolean
  discovery_enabled: boolean
  servicenow_enabled: boolean
  catalyst_enabled: boolean
}

export interface IntegrationCard {
  key: keyof IntegrationSettings
  label: string
  info: string
  description: string
  /** Whose product this talks to, for the logo slot and the marks. */
  vendor?: string
  /** Every vendor named on the card, so the attribution line is complete. */
  names?: string[]
  /** Not tried against the real product yet. */
  preview?: boolean
  /** Where the connection itself is configured, when that is a page. */
  configure?: { to: string; label: string }
}

export const INTEGRATION_SETTINGS_KEY = ["integration-settings"] as const

export function getIntegrationSettings() {
  return api<IntegrationSettings>("/api/integrations/settings/")
}

export function putIntegrationSettings(patch: Partial<IntegrationSettings>) {
  return api<IntegrationSettings>("/api/integrations/settings/", {
    method: "PUT",
    body: JSON.stringify(patch),
  })
}

/** What a saved switch changes elsewhere: the nav, the gates, the list. */
export function afterIntegrationsSaved(
  qc: QueryClient,
  data: IntegrationSettings
) {
  qc.setQueryData(INTEGRATION_SETTINGS_KEY, data)
  void qc.invalidateQueries({ queryKey: ["integrations-enabled"] })
  void qc.invalidateQueries({ queryKey: ["discovery", "status"] })
  void qc.invalidateQueries({ queryKey: ["setup-checklist"] })
}

export const INTEGRATION_CARDS: IntegrationCard[] = [
  {
    key: "virt_proxmox_enabled",
    label: "Proxmox VE sync",
    vendor: "proxmox",
    names: ["proxmox"],
    info: "Reads over the Proxmox VE REST API with a scoped API token. Danbyte never writes to the hypervisor.",
    description:
      "Import clusters, nodes, virtual machines, their interfaces and guest IPs into the existing cluster and VM inventory.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "virt_vcenter_enabled",
    label: "vCenter sync",
    vendor: "vcenter",
    names: ["vcenter"],
    info: "Reads over the vSphere API with a read-only account. Danbyte never writes to the hypervisor.",
    description:
      "Import clusters, hosts, virtual machines, their interfaces and guest IPs into the existing cluster and VM inventory.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "virt_vcloud_enabled",
    label: "Cloud Director sync",
    vendor: "vcloud",
    names: ["vcloud"],
    info: "Reads over the Cloud Director API with an organization-scoped account. The API version is negotiated, and Danbyte never writes to the hypervisor.",
    description:
      "Import organizations, VDCs, vApps, virtual machines, their interfaces and addresses into the existing cluster and VM inventory.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "virt_datalix_enabled",
    label: "Datalix sync",
    vendor: "datalix",
    names: ["datalix"],
    preview: true,
    info: "Reads over the Datalix API with an API key; a read-only key is enough. You choose which servers are read, and Danbyte never writes to Datalix.",
    description:
      "Import KVM servers as virtual machines and dedicated servers as devices, with their addresses and networks.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "dhcp_sync_enabled",
    label: "DHCP sync",
    vendor: "windows",
    names: ["windows"],
    info: "Talks to the DhcpServer PowerShell module over WinRM - no agent on the server. The connecting account should be in the DHCP Administrators group, not a domain admin.",
    description:
      "Sync scopes, exclusion ranges and reservations into IPAM - and push reservations you create here back out.",
    configure: { to: "/windows-servers", label: "Servers" },
  },
  {
    key: "dns_sync_enabled",
    label: "DNS sync",
    vendor: "windows",
    names: ["windows"],
    info: "Reads zones via the DnsServer PowerShell module over the same WinRM connection a DHCP server uses. Record management stays limited to A/AAAA/PTR.",
    description:
      "Reconcile A/AAAA/PTR records against your IP addresses' DNS names, with drift review and optional push.",
    configure: { to: "/dns-zones", label: "Zones" },
  },
  {
    key: "zabbix_enabled",
    label: "Zabbix monitoring",
    vendor: "zabbix",
    names: ["zabbix"],
    info: "Reads over the Zabbix JSON-RPC API with a named API token. Danbyte does not run the checks - it reads what Zabbix already knows.",
    description:
      "Let an existing Zabbix answer for a site's monitoring status, alongside or instead of Danbyte's own engine.",
    configure: { to: "/zabbix", label: "Connection" },
  },
  {
    key: "prtg_enabled",
    label: "PRTG monitoring",
    vendor: "prtg",
    names: ["prtg"],
    info: "Reads over the PRTG classic HTTP API with an API key. Danbyte does not run the sensors - it reads what PRTG already knows.",
    description:
      "Connect an existing PRTG core server and test what Danbyte can read from it.",
    configure: { to: "/prtg", label: "Connection" },
  },
  {
    key: "oxidized_enabled",
    label: "Oxidized config backups",
    info: "Reads oxidized-web's REST API. Configs stay in Oxidized: Danbyte fetches them when someone opens a device's Config tab and keeps nothing. Reading one needs the view config permission on devices.",
    description:
      "Show each device's backed-up configuration, its history and a diff between versions.",
    configure: { to: "/oxidized", label: "Connection" },
  },
  {
    key: "servicenow_enabled",
    label: "ServiceNow",
    vendor: "servicenow",
    names: ["servicenow"],
    info: "Reads over the ServiceNow Table API with an OAuth client or a read-only account. Danbyte never writes to ServiceNow.",
    description:
      "Import devices and sites from a ServiceNow CMDB and review what changed.",
    configure: { to: "/servicenow", label: "Connections" },
  },
  {
    key: "catalyst_enabled",
    label: "Catalyst Center",
    vendor: "catalyst",
    names: ["catalyst"],
    preview: true,
    info: "Reads over the Catalyst Center Intent API with a read-only account. Danbyte never writes to the controller.",
    description:
      "Import switches, routers, access points and their interfaces from Cisco Catalyst Center and review what changed.",
    configure: { to: "/catalyst", label: "Connections" },
  },
  {
    key: "discovery_enabled",
    label: "Discovery",
    info: "Logs in with each host's own credential or a shared one and reads the OS and the package list - fixed commands, no sudo, nothing written - and scans TCP ports for services. Only hosts inside a profile's scope and with a recorded authorisation are read. The deployment must allow it too; its switch, the transports, nmap and the deny subnets are under Monitoring → Settings.",
    description:
      "Read installed packages and open ports from devices and VMs, so vulnerability matching sees exact versions.",
  },
  {
    key: "ai_access_enabled",
    label: "Agent access (MCP)",
    info: "Speaks the Model Context Protocol over HTTP at /api/mcp/. An assistant authenticates with an API token and sees exactly what that account sees - the same tenant, sites and objects, through the same permissions.",
    description:
      "Let assistants and agents read this tenant's data from your own tooling. Reading only, until you also allow writes.",
    configure: { to: "/agent-access", label: "Tokens & calls" },
  },
  {
    key: "ai_writes_enabled",
    label: "Agent access: allow writes",
    info: "A write still needs the token's own create/change/delete permission, and a delete has to name the object it removes. Every change is recorded in the change log under that account. Tenant policy can keep assistants to proposing.",
    description:
      "Also let an assistant create, edit and delete objects. Leave this off if you want questions answered but nothing changed.",
  },
  {
    key: "ai_chat_enabled",
    label: "Assistant chat",
    info: "Adds a chat to the top bar. Unlike agent access, Danbyte itself calls a model, so the conversation and the data it reads go to whichever provider a deployment admin configured. Pick the local provider to keep everything on your own network.",
    description:
      "Ask questions about this tenant's data from inside Danbyte, in a panel beside the docs button.",
    configure: { to: "/settings/security", label: "Model" },
  },
]
