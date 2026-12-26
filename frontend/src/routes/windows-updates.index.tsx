import { useMemo } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { WindowsUpdateRow } from "@/lib/api"
import { useUrlSearch } from "@/lib/url-filters"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { useUrlTableFilters } from "@/components/table-filters"
import {
  buildWindowsUpdateColumns,
  updateKey,
} from "@/components/columns/update-columns"

// Every Windows update some host has (#451), most hosts first. An update opens
// the hosts that have it and those that don't.

export const Route = createFileRoute("/windows-updates/")({
  component: WindowsUpdatesPage,
})

function WindowsUpdatesPage() {
  const [q, setQ] = useUrlSearch()
  const query = useQuery({
    queryKey: ["windows-updates"],
    queryFn: () =>
      api<{ count: number; results: WindowsUpdateRow[] }>(
        "/api/windows-updates/"
      ),
  })
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const all = query.data?.results ?? []
    return needle
      ? all.filter((r) => `${r.kb} ${r.build}`.toLowerCase().includes(needle))
      : all
  }, [query.data, q])
  const columns = useMemo(() => buildWindowsUpdateColumns(), [])
  const {
    rail,
    filteredRows,
    columns: wired,
  } = useUrlTableFilters(columns, rows)
  const key = updateKey(q)
  return (
    <ListPageShell
      title="Windows updates"
      count={query.data ? filteredRows.length : undefined}
      page={query.data}
      rail={query.isLoading ? null : rows.length > 0 ? rail : undefined}
      search={{ value: q, onChange: setQ, placeholder: "KB or build…" }}
      query={query}
    >
      {rows.length > 0 ? (
        <DataTable
          data={filteredRows}
          columns={wired}
          flexColumn="kind"
          tableId="windows-updates"
          exportName="windows-updates"
          exportTitle="Windows updates"
          autoColumns={false}
        />
      ) : q.trim() ? (
        <EmptyState title={`No host has ${key ?? `"${q.trim()}"`} installed.`}>
          {key ? (
            <Link
              to="/windows-updates/$update"
              params={{ update: key }}
              className="text-foreground underline underline-offset-2"
            >
              See whether a newer update has it
            </Link>
          ) : (
            "Search for a KB, such as KB5044281, or a build."
          )}
        </EmptyState>
      ) : (
        <EmptyState title="No updates yet.">
          Danbyte lists them after a{" "}
          <Link to="/discovery" className="link">
            discovery profile
          </Link>{" "}
          has read the installed software of a Windows host.
        </EmptyState>
      )}
    </ListPageShell>
  )
}
