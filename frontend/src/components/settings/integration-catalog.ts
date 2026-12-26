import type { QueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"

/**
 * The integration catalog: one row per switch on Settings → Integrations,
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
  virt_azure_enabled: boolean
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
  configure?: { to: string; hash?: string; label: string }
}

export const INTEGRATION_SETTINGS_KEY = ["integration-settings"] as const

export function getIntegrationSettings() {
  return api<IntegrationSettings>("/api/integrations/settings/")
}

/** How the connections of one integration are doing. */
export interface ConnectionState {
  count: number
  /** With one connection, its name. */
  name: string
  off: number
  failed: number
  last_at: string | null
}

export function getIntegrationConnections() {
  return api<Partial<Record<keyof IntegrationSettings, ConnectionState>>>(
    "/api/integrations/settings/connections/"
  )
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
  void qc.invalidateQueries({ queryKey: ["integration-connections"] })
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
    info: "Uses the Proxmox VE API with a token. Danbyte only reads.",
    description: "Import clusters, nodes, VMs, interfaces and IP addresses.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "virt_vcenter_enabled",
    label: "vCenter sync",
    vendor: "vcenter",
    names: ["vcenter"],
    info: "Uses the vSphere API with a read-only account. Danbyte only reads.",
    description: "Import clusters, hosts, VMs, interfaces and IP addresses.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "virt_vcloud_enabled",
    label: "Cloud Director sync",
    vendor: "vcloud",
    names: ["vcloud"],
    info: "Uses the Cloud Director API with an account of the organization. Danbyte only reads.",
    description:
      "Import organizations, VDCs, vApps, VMs, interfaces and IP addresses.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "virt_datalix_enabled",
    label: "Datalix sync",
    vendor: "datalix",
    names: ["datalix"],
    info: "Uses the Datalix API. A read-only key is enough. You choose which servers are read.",
    description:
      "Import KVM servers as VMs and dedicated servers as devices, with addresses and networks.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "virt_azure_enabled",
    label: "Azure sync",
    vendor: "azure",
    names: ["azure"],
    info: "Needs an app registration with the role Reader. You choose which subscriptions are read.",
    description:
      "Import virtual networks as prefixes and virtual machines with their addresses.",
    configure: { to: "/virtualization-sources", label: "Sources" },
  },
  {
    key: "dhcp_sync_enabled",
    label: "DHCP sync",
    vendor: "windows",
    names: ["windows"],
    info: "Uses PowerShell over WinRM, so nothing is installed on the server. The account must be in the DHCP Administrators group. It does not need to be a domain administrator.",
    description:
      "Read scopes, exclusions, leases and reservations from Windows DHCP. Reservations you add in Danbyte are saved on the server.",
    configure: { to: "/windows-servers", label: "Servers" },
  },
  {
    key: "dns_sync_enabled",
    label: "DNS sync",
    vendor: "windows",
    names: ["windows"],
    info: "Uses PowerShell over WinRM, with the same connection as DHCP sync. Danbyte changes only A, AAAA and PTR records.",
    description:
      "Compare DNS records with the DNS names of your IP addresses, and correct the server if you choose to.",
    configure: { to: "/dns-zones", label: "Zones" },
  },
  {
    key: "zabbix_enabled",
    label: "Zabbix monitoring",
    vendor: "zabbix",
    names: ["zabbix"],
    info: "Uses the Zabbix API with a token. Danbyte only reads, unless you turn on provisioning on the Zabbix page.",
    description:
      "Show the monitoring status from Zabbix, with or instead of Danbyte's own checks.",
    configure: { to: "/zabbix", label: "Connection" },
  },
  {
    key: "prtg_enabled",
    label: "PRTG monitoring",
    vendor: "prtg",
    names: ["prtg"],
    info: "Uses the PRTG API with a key. Danbyte only reads, unless you turn on writing on the PRTG page.",
    description: "Show the status and sensors from PRTG on devices and VMs.",
    configure: { to: "/prtg", label: "Connection" },
  },
  {
    key: "oxidized_enabled",
    label: "Oxidized config backups",
    info: "Uses the oxidized-web API. Danbyte reads a config when someone opens it and does not save it. Users need the view config permission on the device.",
    description:
      "Show the saved config of a device, older versions and the differences.",
    configure: { to: "/oxidized", label: "Connection" },
  },
  {
    key: "servicenow_enabled",
    label: "ServiceNow",
    vendor: "servicenow",
    names: ["servicenow"],
    info: "Uses the ServiceNow Table API with OAuth or a read-only account. Danbyte only reads.",
    description:
      "Import devices and sites from ServiceNow, after you review them.",
    configure: { to: "/servicenow", label: "Connections" },
  },
  {
    key: "catalyst_enabled",
    label: "Catalyst Center",
    vendor: "catalyst",
    names: ["catalyst"],
    preview: true,
    info: "Uses the Catalyst Center API with a read-only account. Danbyte only reads.",
    description:
      "Import switches, routers, access points and interfaces, after you review them.",
    configure: { to: "/catalyst", label: "Connections" },
  },
  {
    key: "discovery_enabled",
    label: "Discovery",
    info: "Signs in to devices and VMs with their login or a shared login and runs fixed commands, without sudo. It also scans TCP ports. Only hosts in a discovery profile are read, and only after someone authorizes it. Discovery must also be on for the installation, under Settings → Monitoring → Discovery.",
    description:
      "Read installed packages and open ports, to find known vulnerabilities.",
  },
  {
    key: "ai_access_enabled",
    label: "Agent access (MCP)",
    info: "For assistants outside Danbyte, at /api/mcp/. They sign in with an API token and see what the user of the token can see.",
    description: "Let outside AI assistants read the data of this tenant.",
    configure: { to: "/agent-access", label: "Tokens & calls" },
  },
  {
    key: "ai_writes_enabled",
    label: "Agent access: allow writes",
    info: "The API token must also have permission for the change. To delete an object, the assistant must give its name. Every change is in the change log.",
    description:
      "Let outside AI assistants also add, change and delete objects.",
  },
  {
    key: "ai_chat_enabled",
    label: "Assistant chat",
    info: "Your questions and the data the chat reads go to the model provider that the administrator chose. With a local model they stay in your network.",
    description: "Ask questions about the data of this tenant.",
    configure: {
      to: "/settings/integrations",
      hash: "assistant-model",
      label: "Model",
    },
  },
]
