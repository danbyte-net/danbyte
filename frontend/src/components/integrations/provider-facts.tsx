import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { TimeCell } from "@/components/cells/time-ago"
import { KvCard } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"

type Target = { virtual_machine: string } | { device: string }

interface Facts {
  node?: string
  cluster?: string
  cputype?: string
  ostype?: string
  hostname?: string
  location?: string
  mitigation?: string
  proxmoxid?: number
  uplink?: number
  maxuplink?: number
  extradisk?: number
  port?: number
  expires?: number
  autorenew?: boolean
}

interface ProviderFacts {
  source: { id: string; name: string } | null
  service: string
  read_at: string | null
  facts: Facts
}

/** What the provider that rents a server out says about it; nothing for a
 * server of your own, or while the integration is off. */
export function useProviderFacts(target: Target) {
  const toggles = useQuery({
    queryKey: ["integrations-enabled"],
    queryFn: () => api<Record<string, boolean>>("/api/integrations/enabled/"),
    staleTime: 5 * 60_000,
  })
  return useQuery({
    queryKey: ["provider-facts", target],
    queryFn: () =>
      api<ProviderFacts>(`/api/provider-facts/?${new URLSearchParams(target)}`),
    enabled: !!toggles.data?.virt_datalix,
  })
}

const speed = (mbit: number) =>
  mbit >= 1000 ? `${mbit / 1000} Gbps` : `${mbit} Mbps`

export function factRows(f: Facts): KvRow[] {
  const rows: [string, string | undefined][] = [
    ["Data center", f.location],
    ["Host", f.node],
    ["Cluster", f.cluster],
    ["VM number", f.proxmoxid ? String(f.proxmoxid) : undefined],
    ["Hostname", f.hostname],
    ["Operating system", f.ostype],
    ["CPU type", f.cputype],
    [
      "Uplink",
      f.uplink
        ? speed(f.uplink) +
          (f.maxuplink && f.maxuplink > f.uplink
            ? `, up to ${speed(f.maxuplink)}`
            : "")
        : undefined,
    ],
    ["DDoS protection", f.mitigation],
    ["SSH port", f.port ? String(f.port) : undefined],
    [
      "Renews by itself",
      f.autorenew === undefined ? undefined : f.autorenew ? "Yes" : "No",
    ],
  ]
  return rows.flatMap(([label, value]) => (value ? [{ label, value }] : []))
}

const DAY = 86_400_000

function PaidUntil({ expires }: { expires: number }) {
  const at = expires * 1000
  const left = at - Date.now()
  return (
    <span className="flex items-center gap-2">
      <TimeCell iso={new Date(at).toISOString()} />
      {left < 0 ? (
        <Badge variant="destructive">Expired</Badge>
      ) : (
        left < 14 * DAY && <Badge variant="warning">Ends soon</Badge>
      )}
    </span>
  )
}

export function ProviderFactsCard({ target }: { target: Target }) {
  const { data } = useProviderFacts(target)
  if (!data?.source) return null
  const f = data.facts
  return (
    <KvCard
      title={`At ${data.source.name}`}
      rows={[
        ...(f.expires
          ? [{ label: "Paid until", value: <PaidUntil expires={f.expires} /> }]
          : []),
        ...factRows(f),
        ...(data.read_at
          ? [{ label: "Read", value: <TimeCell iso={data.read_at} /> }]
          : []),
      ]}
    />
  )
}
