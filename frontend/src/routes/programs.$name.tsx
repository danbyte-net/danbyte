import { useMemo } from "react"
import { createFileRoute } from "@tanstack/react-router"

import type { ProgramHost } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { useUrlSearch } from "@/lib/url-filters"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { wireFacetColumns } from "@/components/table-filters"
import { buildProgramHostColumns } from "@/components/columns/inventory-columns"

// One program or package a read found (#451): every host that has it now, with
// its version. The global search leads here.

export const Route = createFileRoute("/programs/$name")({
  component: ProgramPage,
})

const FACETS = ["version", "kind", "site"]

function ProgramPage() {
  const { name } = Route.useParams()
  const [q, setQ] = useUrlSearch()
  const facetColumns = useMemo(() => buildProgramHostColumns(), [])
  const list = useServerList<ProgramHost>({
    endpoint: "/api/program-hosts/",
    queryKey: "program-hosts",
    columns: facetColumns,
    facets: FACETS,
    params: { name },
    facetParams: { name },
  })
  const { selectedValues, toggleValue } = list
  const columns = useMemo(
    () => wireFacetColumns(facetColumns, selectedValues, toggleValue),
    [facetColumns, selectedValues, toggleValue]
  )
  return (
    <ListPageShell
      title={name}
      count={list.query.data ? list.total : undefined}
      rail={list.rail}
      search={{ value: q, onChange: setQ, placeholder: "Filter hosts…" }}
      query={list.query}
    >
      <DataTable
        data={list.rows}
        columns={columns}
        {...list.tableProps}
        flexColumn="name"
        tableId="program-hosts"
        exportName={`hosts-${name}`}
        autoColumns={false}
      />
    </ListPageShell>
  )
}
