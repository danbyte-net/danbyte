import { useMemo, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import type { ChangeSet } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildChangeSetColumns } from "@/components/columns/change-set-columns"
import { ChangeSetDialog } from "@/components/change-sets/parts"
import { PlanningNav } from "@/components/planning/planning-nav"

// Changes prepared together and merged in one step (#582).

export const Route = createFileRoute("/change-sets/")({
  component: ChangeSetsPage,
})

export function ChangeSetsPage() {
  const [q, setQ] = useUrlSearch()
  const [adding, setAdding] = useState(false)
  const { canDo } = useMe()
  const query = useQuery({
    queryKey: ["change-sets", "all"],
    queryFn: () => apiAll<ChangeSet>("/api/change-sets/"),
  })
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return (query.data?.results ?? []).filter((r) =>
      `${r.name} ${r.description} ${r.created_by_username ?? ""} ${r.proposer?.name ?? ""}`
        .toLowerCase()
        .includes(needle)
    )
  }, [query.data, q])
  const columns = useMemo(() => buildChangeSetColumns(), [])
  const {
    rail,
    filteredRows,
    columns: wired,
  } = useUrlTableFilters(columns, rows)

  return (
    <ListPageShell
      title="Change sets"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, author…",
      }}
      actions={<PlanningNav value="sets" />}
      add={
        canDo("changeset", "add") && (
          <Button size="sm" onClick={() => setAdding(true)}>
            New change set
          </Button>
        )
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wired}
        flexColumn="description"
        tableId="change-sets"
      />
      {adding && <ChangeSetDialog onOpenChange={setAdding} />}
    </ListPageShell>
  )
}
