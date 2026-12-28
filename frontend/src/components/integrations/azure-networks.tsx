import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"

import type { VirtNetwork } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Badge } from "@/components/ui/badge"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { QueryError } from "@/components/query-error"

/** Prefixes shown in a row before "and … more". */
const SHOWN = 6

/** Public addresses are kept in a row of their own that is no network. */
export const azureNetworksQuery = (sourceId: string) => ({
  queryKey: ["azure-networks", sourceId],
  queryFn: async () => {
    const all = await apiAll<VirtNetwork>(
      `/api/virt-networks/?source=${sourceId}`
    )
    return all.results.filter((n) => n.ext_key !== "public")
  },
})

/** The virtual networks of an Azure source, each with its prefixes and VRF. */
export function AzureNetworks({
  sourceId,
  onReview,
}: {
  sourceId: string
  onReview: () => void
}) {
  const query = useQuery(azureNetworksQuery(sourceId))
  const rows = query.data ?? []

  const columns: ColumnDef<VirtNetwork>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => (
        <SortHeader column={column} label="Virtual network" />
      ),
      cell: ({ row }) => (
        <span className="font-medium">{row.original.name}</span>
      ),
    },
    {
      id: "state",
      accessorKey: "state",
      header: "State",
      enableSorting: false,
      cell: ({ row }) => <State network={row.original} onReview={onReview} />,
    },
    {
      id: "vrf",
      accessorFn: (n) => (n.state === "here" ? (n.vrf?.name ?? "Global") : ""),
      header: ({ column }) => <SortHeader column={column} label="VRF" />,
      cell: ({ row: { original: n } }) =>
        !n.prefixes?.length ? null : n.vrf ? (
          <Link to="/vrfs/$id" params={{ id: n.vrf.id }} className="link">
            {n.vrf.name}
          </Link>
        ) : (
          "Global"
        ),
    },
    {
      id: "prefixes",
      accessorFn: (n) => (n.prefixes ?? []).map((p) => p.cidr).join(" "),
      header: "Prefixes",
      enableSorting: false,
      cell: ({ row: { original: n } }) => {
        const all = n.prefixes ?? []
        if (!all.length)
          return (
            <span className="font-mono text-xs text-muted-foreground">
              {(n.facts?.spaces ?? []).join(", ")}
            </span>
          )
        return (
          <span className="flex flex-wrap gap-x-3 gap-y-1 font-mono text-xs">
            {all.slice(0, SHOWN).map((p) => (
              <Link
                key={p.id}
                to="/prefixes/$id"
                params={{ id: p.id }}
                className="link"
              >
                {p.cidr}
              </Link>
            ))}
            {all.length > SHOWN && (
              <span className="text-muted-foreground">
                and {all.length - SHOWN} more
              </span>
            )}
          </span>
        )
      },
    },
    {
      id: "region",
      accessorFn: (n) => n.region_name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Region" />,
    },
    {
      id: "subscription",
      accessorFn: (n) => n.facts?.subscription_name ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="Subscription" />
      ),
    },
    {
      id: "peers",
      accessorFn: (n) => (n.facts?.peers ?? []).join(", "),
      header: "Peered with",
      enableSorting: false,
    },
  ]

  if (query.isError) return <QueryError error={query.error} />
  if (query.data && !rows.length)
    return (
      <EmptyState title="No virtual networks yet.">
        They appear after the first sync.
      </EmptyState>
    )
  return (
    <DataTable
      data={rows}
      total={rows.length}
      columns={columns}
      tableId="azure-networks"
      flexColumn="prefixes"
      embedded
      searchable
      searchPlaceholder="Search virtual networks…"
    />
  )
}

function State({
  network,
  onReview,
}: {
  network: VirtNetwork
  onReview: () => void
}) {
  if (network.state === "here")
    return <Badge variant="success">In Danbyte</Badge>
  if (network.state === "ignored")
    return <Badge variant="secondary">Ignored</Badge>
  if (network.state === "gone")
    return <Badge variant="warning">No longer in Azure</Badge>
  return (
    <button type="button" className="link" onClick={onReview}>
      In review
    </button>
  )
}
