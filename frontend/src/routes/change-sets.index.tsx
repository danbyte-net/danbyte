import { useMemo, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import type { ChangeSet } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"
import { useUrlTab } from "@/lib/use-url-tab"
import { useWaitingSets } from "@/lib/change-set-waiting"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildChangeSetColumns } from "@/components/columns/change-set-columns"
import { ChangeSetDialog } from "@/components/change-sets/parts"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { PlanningNav } from "@/components/planning/planning-nav"

// Changes prepared together and merged in one step (#582).

export const Route = createFileRoute("/change-sets/")({
  component: ChangeSetsPage,
})

type View = "all" | "waiting" | "without"

const VIEW: Record<View, string> = {
  all: "",
  waiting: "?waiting=me",
  without: "?without_approval=1",
}

export function ChangeSetsPage() {
  const [q, setQ] = useUrlSearch()
  const [adding, setAdding] = useState(false)
  const { canDo } = useMe()
  const waiting = useWaitingSets()
  const [asked, setView] = useUrlTab<View>("all", "view", [
    "all",
    "waiting",
    "without",
  ])
  // Only for those who approve: anybody else has the one list.
  const view = waiting.approves ? asked : "all"
  const query = useQuery({
    queryKey: ["change-sets", view],
    queryFn: () => apiAll<ChangeSet>(`/api/change-sets/${VIEW[view]}`),
  })
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return (query.data?.results ?? []).filter((r) =>
      `${r.name} ${r.description} ${r.created_by_username ?? ""} ${r.proposer?.name ?? ""}`
        .toLowerCase()
        .includes(needle)
    )
  }, [query.data, q])
  const columns = useMemo(
    () => buildChangeSetColumns(view === "without"),
    [view]
  )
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
      {waiting.approves && (
        <div className="mb-3">
          <SegmentedTabs<View>
            label="Change sets shown"
            value={view}
            onValueChange={setView}
            items={[
              { value: "all", label: "All" },
              {
                value: "waiting",
                label: "Waiting for me",
                count: waiting.count,
              },
              { value: "without", label: "Merged without approval" },
            ]}
          />
        </div>
      )}
      <DataTable
        data={filteredRows}
        columns={wired}
        flexColumn={view === "without" ? "reason" : "description"}
        tableId={view === "without" ? "change-sets-without" : "change-sets"}
      />
      {adding && <ChangeSetDialog onOpenChange={setAdding} />}
    </ListPageShell>
  )
}
