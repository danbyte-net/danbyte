import { useMemo } from "react"
import type { ReactNode } from "react"

import type { SiteOverviewRow } from "@/lib/api"
import { useUrlSearch } from "@/lib/url-filters"
import { useSitesOverview } from "@/lib/use-sites-overview"
import {
  SITE_PREFIX_ROLE_FACET,
  buildSiteOverviewColumns,
} from "@/components/columns/site-overview-columns"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { PlannedStatusNotice } from "@/components/planned-status-notice"
import { useUrlTableFilters } from "@/components/table-filters"

const NO_ROWS: SiteOverviewRow[] = []
const NO_STATUSES: string[] = []
/** Its own URL param: a tags-style facet would take `tag`. */
const ROLE_PARAM = { prefix_role: "prefix_role" }

/** Sites → Overview: every site's risk and what it holds, worst first as the
 * server sorts them (docs/features/site-overview.md). */
export function SitesOverview({ viewSwitch }: { viewSwitch: ReactNode }) {
  const [q, setQ] = useUrlSearch()
  const query = useSitesOverview()
  const rackStatuses = query.data?.installed_rack_statuses ?? NO_STATUSES
  const columns = useMemo(
    () => [
      ...buildSiteOverviewColumns({ installed_rack_statuses: rackStatuses }),
      SITE_PREFIX_ROLE_FACET,
    ],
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
  } = useUrlTableFilters(columns, rows, { params: ROLE_PARAM })
  const shown = useMemo(
    () => wired.filter((c) => c.id !== SITE_PREFIX_ROLE_FACET.id),
    [wired]
  )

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
        <PlannedStatusNotice className="mb-2" />
      )}
      <DataTable
        data={filteredRows}
        columns={shown}
        tableId="sites-overview"
        exportName="sites-overview"
        exportTitle="Sites overview"
      />
    </ListPageShell>
  )
}
