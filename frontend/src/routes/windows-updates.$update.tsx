import { useMemo } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { WindowsUpdateDetail, WindowsUpdateHost } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { useUrlSearch } from "@/lib/url-filters"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { wireFacetColumns } from "@/components/table-filters"
import {
  MicrosoftLink,
  buildWindowsUpdateHostColumns,
} from "@/components/columns/update-columns"

// One Windows update (#451): every Windows host Danbyte has read, and whether
// it has the update, has it in a newer one, lacks it, or nobody knows.

export const Route = createFileRoute("/windows-updates/$update")({
  component: WindowsUpdatePage,
})

const FACETS = ["verdict", "os", "site", "os_updated"]

function WindowsUpdatePage() {
  const { update } = Route.useParams()
  const base = `/api/windows-updates/${encodeURIComponent(update)}/`
  const [q, setQ] = useUrlSearch()
  const detail = useQuery({
    queryKey: ["windows-update", update],
    queryFn: () => api<WindowsUpdateDetail>(base),
  })
  const facetColumns = useMemo(() => buildWindowsUpdateHostColumns(), [])
  const list = useServerList<WindowsUpdateHost>({
    endpoint: `${base}hosts/`,
    queryKey: "windows-update-hosts",
    columns: facetColumns,
    facets: FACETS,
  })
  const { selectedValues, toggleValue } = list
  const columns = useMemo(
    () => wireFacetColumns(facetColumns, selectedValues, toggleValue),
    [facetColumns, selectedValues, toggleValue]
  )
  const u = detail.data
  return (
    <ListPageShell
      title={u ? u.kb || `Cumulative update ${u.build}` : update}
      backTo="/windows-updates"
      backLabel="Windows updates"
      count={list.query.data ? list.total : undefined}
      rail={list.rail}
      search={{ value: q, onChange: setQ, placeholder: "Filter hosts…" }}
      summary={u && <About update={u} />}
      query={list.query}
    >
      <DataTable
        data={list.rows}
        columns={columns}
        {...list.tableProps}
        flexColumn="name"
        tableId="windows-update-hosts"
        exportName={`hosts-${u?.id ?? update}`}
        autoColumns={false}
      />
    </ListPageShell>
  )
}

function About({ update: u }: { update: WindowsUpdateDetail }) {
  return (
    <p className="flex max-w-4xl flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
      {u.kb && <MicrosoftLink kb={u.kb} url={u.url} />}
      {u.kb && u.builds.length > 0 && (
        <span>
          Build{" "}
          <span className="font-mono text-foreground">
            {u.builds.join(", ")}
          </span>
        </span>
      )}
      <span>
        {u.builds.length > 0
          ? "Windows updates replace each other. A host with a newer build has this one too."
          : "Microsoft's data has no build for this KB. A host without it can have it in a newer update."}
      </span>
    </p>
  )
}
