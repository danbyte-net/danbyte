import { useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { NATRule } from "@/lib/api"
import type { ConnectHost } from "@/lib/connect-host"
import { readKept, writeKept } from "@/lib/kept-here"

/** One address a device or VM can be reached at (monitoring/connect_addresses.py).
 * One behind a 1:1 NAT rule is not assigned to it. */
export interface HostAddress {
  kind: "primary" | "oob" | "nat"
  /** Of the IP address. */
  id: string
  address: string
  public: boolean
  rule_id: string | null
}

export interface HostAddresses {
  /** What Connect can choose from, the one it takes by itself first. */
  addresses: HostAddress[]
  /** The static 1:1 rules that lead here. */
  nat_rules: NATRule[]
}

type Host = Pick<ConnectHost, "kind" | "id">

export function useHostAddresses(host: Host, enabled = true) {
  const path = host.kind === "device" ? "devices" : "virtual-machines"
  return useQuery({
    queryKey: ["host-addresses", host.kind, host.id],
    queryFn: () => api<HostAddresses>(`/api/${path}/${host.id}/addresses/`),
    enabled,
  })
}

/** What an address is called next to the others of its host. */
export function addressLabel(a: Pick<HostAddress, "kind" | "public">): string {
  if (a.kind === "primary") return "Primary IP"
  if (a.kind === "oob") return "OOB IP"
  return a.public ? "Public IP" : "External IP"
}

/**
 * Which address Connect goes to: the first one, or what this person last chose
 * for the host. The menu and the terminal's dialog share it. `offered` is empty
 * when there is nothing to choose.
 */
export function useConnectAddress(host: Host, enabled: boolean) {
  const qc = useQueryClient()
  const q = useHostAddresses(host, enabled)
  const storeKey = `danbyte.connect.address.${host.id}`
  const choiceKey = ["connect-address", host.id]
  const kept = useQuery({
    queryKey: choiceKey,
    queryFn: () => readKept<string>(storeKey),
    initialData: () => readKept<string>(storeKey),
    staleTime: Infinity,
  })
  const all = q.data?.addresses ?? []
  // A lone one behind NAT isn't what Connect takes by itself, so it shows.
  const offered = all.length > 1 || all.at(0)?.kind === "nat" ? all : []
  const first = offered.at(0)
  const current = offered.find((a) => a.id === kept.data) ?? first
  const usual = !current || (current === first && current.kind !== "nat")
  return {
    offered,
    current,
    /** What the server is asked for: nothing means its usual address. */
    asked: usual ? "" : current.id,
    /** Known, or not to be had: Connect then goes where it goes by itself. */
    ready: !q.isPending || q.failureCount > 0,
    choose: (id: string) => {
      qc.setQueryData(choiceKey, id)
      writeKept(storeKey, id === first?.id ? null : id)
    },
  }
}
