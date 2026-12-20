import { useMemo } from "react"
import type { ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { SiteOverview, SiteOverviewRow } from "@/lib/api"
import { useUrlSearch } from "@/lib/url-filters"
import { buildSiteOverviewColumns } from "@/components/columns/site-overview-columns"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { useUrlTableFilters } from "@/components/table-filters"

const NO_ROWS: SiteOverviewRow[] = []
const NO_STATUSES: string[] = []

/** Sites → Overview: every site's risk and what it holds, worst first as the
 * server sorts them (docs/features/site-overview.md). */
export function SitesOverview({ viewSwitch }: { viewSwitch: ReactNode }) {
  const [q, setQ] = useUrlSearch()
  const query = useQuery({
    queryKey: ["sites", "overview"],
    queryFn: () => api<SiteOverview>("/api/sites/overview/"),
  })
  const rackStatuses = query.data?.installed_rack_statuses ?? NO_STATUSES
  const columns = useMemo(
    () => buildSiteOverviewColumns({ installed_rack_statuses: rackStatuses }),
    [rackStatuses]
  )
  const all = query.data?.results ?? NO_ROWS
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    if (!needle) return all
    return all.filter((r) =>
      [r.name, r.region?.name ?? ""].some((s) =>
        s.toLowerCase().includes(needle)
      )
    )
  }, [all, q])
  const {
    rail,
    filteredRows,
    columns: wired,
  } = useUrlTableFilters(columns, rows)

  return (
    <ListPageShell
      title="Sites"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name or region…",
      }}
      actions={viewSwitch}
      query={query}
    >
      {query.data && !query.data.planned_devices_marked && (
        <p className="mb-2 text-xs text-muted-foreground">
          Planned devices count as installed until their status is marked
          planned.{" "}
          <Link to="/statuses" className="text-foreground underline">
            Open statuses
          </Link>
        </p>
      )}
      <DataTable
        data={filteredRows}
        columns={wired}
        tableId="sites-overview"
        exportName="sites-overview"
        exportTitle="Sites overview"
      />
    </ListPageShell>
  )
}
