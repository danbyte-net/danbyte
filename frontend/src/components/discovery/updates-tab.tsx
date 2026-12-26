import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { HostUpdate, HostUpdatePage, HostUpdatesState } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useListSearch } from "@/lib/url-filters"
import { useMe } from "@/lib/use-me"
import { FilterPanelScope } from "@/components/filter-panel"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { DayAgo } from "@/components/cells/day-ago"
import { TimeCell } from "@/components/cells/time-ago"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildHostUpdateColumns } from "@/components/columns/update-columns"
import type { PackageHost } from "@/components/discovery/packages-tab"
import { MayReadLink } from "@/components/discovery/windows-parts"
import { InfoTip } from "@/components/ui/info-tip"

// The Updates tab on a Windows device or VM (#451): the updates its last read
// found, newest first. A list that was never read is said, not shown as empty.

/** Up to here a filter panel takes more room than it saves. */
const FEW = 20

const PATH: Record<PackageHost, string> = {
  device: "devices",
  virtual_machine: "virtual-machines",
}

const TABLE_ID: Record<PackageHost, string> = {
  device: "device-updates",
  virtual_machine: "vm-updates",
}

export function UpdatesTab({ kind, id }: { kind: PackageHost; id: string }) {
  const url = `/api/${PATH[kind]}/${id}/updates/`
  const q = useQuery({
    queryKey: ["host-updates", kind, id],
    queryFn: () => apiAll<HostUpdate>(url),
  })
  const head = useQuery({
    queryKey: ["host-updates", kind, id, "head"],
    queryFn: () => api<HostUpdatePage>(`${url}?page_size=1`),
  })
  const known = head.data?.updates
  const source = known?.source ?? ""
  const rows = useMemo(() => q.data?.results ?? [], [q.data])
  // The registry has no kind, and "Cumulative update" is the name already.
  const kinds = rows.some((r) => r.kind && r.kind !== "Cumulative update")
  const columns = useMemo(
    () => buildHostUpdateColumns({ source, kinds }),
    [source, kinds]
  )
  const {
    rail,
    columns: wired,
    filteredRows,
  } = useUrlTableFilters(columns, rows)

  if (q.isLoading || head.isLoading) return <Loading />
  if (q.isError || head.isError)
    return <QueryError error={q.error ?? head.error} />
  if (!known) return <EmptyState title="Only Windows updates are read." />
  if (!known.read_at) return <NotRead known={known} />
  if (rows.length === 0) return <EmptyState title="No updates installed." />
  return (
    <FilterPanelScope rail={rail} inTable startClosed={rows.length < FEW}>
      <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
        {rail}
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            {known.last_updated_on && (
              <span className="text-foreground">
                Last updated <DayAgo value={known.last_updated_on} />
              </span>
            )}
            <span className="flex items-center gap-1">
              Read <TimeCell iso={known.read_at} />
            </span>
            {known.state !== "read" && (
              <span className="flex items-center gap-1 text-amber-700 dark:text-amber-400">
                The last read of this host did not get them
                <InfoTip>
                  <Why known={known} />
                </InfoTip>
              </span>
            )}
          </p>
          <DataTable
            tableId={TABLE_ID[kind]}
            data={filteredRows}
            total={q.data?.count}
            columns={wired}
            flexColumn={kinds ? "kind" : "update"}
            searchable
            searchPlaceholder="Search updates…"
            exportName={TABLE_ID[kind]}
            autoColumns={false}
          />
        </div>
      </div>
    </FilterPanelScope>
  )
}

/** The Overview's "36 days ago", as the way to the tab. */
export function OsUpdated({ day }: { day: string }) {
  const { canDo } = useMe()
  const search = useListSearch()
  if (!canDo("installedsoftware", "view")) return <DayAgo value={day} />
  return (
    <Link
      to="."
      search={{ ...search, tab: "updates" } as never}
      className="link"
    >
      <DayAgo value={day} />
    </Link>
  )
}

const TITLE: Record<HostUpdatesState["state"], string> = {
  read: "",
  refused: "The account may not read the updates.",
  failed: "The updates could not be read.",
  unknown: "The updates are not known yet.",
}

function NotRead({ known }: { known: HostUpdatesState }) {
  return (
    <EmptyState title={TITLE[known.state]}>
      <Why known={known} />
    </EmptyState>
  )
}

/** Why there is no list, and what to do about it. */
function Why({ known }: { known: HostUpdatesState }) {
  return (
    <>
      {known.state === "refused" ? (
        <>
          An administrator of the host can give this one account the right to
          read them. <MayReadLink />
        </>
      ) : known.state === "failed" ? (
        "Windows gave an error. The next read tries again."
      ) : (
        "Run the inventory of this host again. If an Outpost reads it, update that Outpost first."
      )}
      {known.error && (
        <span className="mt-1 block font-mono text-xs">{known.error}</span>
      )}
    </>
  )
}
