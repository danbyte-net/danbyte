import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { apiAll } from "@/lib/api-all"
import type { Station } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildStationColumns } from "@/components/columns/station-columns"
import { ListPageShell } from "@/components/list-page-shell"
import { StationDeleteDialog } from "@/components/station-delete-dialog"
import { useUrlTableFilters } from "@/components/table-filters"

export const Route = createFileRoute("/stations/")({ component: StationsPage })

function StationsPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Station | null>(null)
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("station", "add")
  const canEdit = canDo("station", "change")
  const canDelete = canDo("station", "delete")

  const query = useQuery({
    queryKey: ["stations", q],
    queryFn: () =>
      apiAll<Station>(
        `/api/stations/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })

  const handleDelete = useCallback((s: Station) => setDeleting(s), [])
  const columns = useMemo<ColumnDef<Station>[]>(
    () =>
      buildStationColumns({
        selection: true,
        humanIds,
        actions: {
          editTo: "/stations/$id/edit",
          editParams: (s) => ({ id: s.id }),
          canEdit: () => canEdit,
          onDelete: handleDelete,
          canDelete: () => canDelete,
        },
      }),
    [handleDelete, canEdit, canDelete, humanIds]
  )

  const allRows = query.data?.results ?? []
  const {
    rail,
    filteredRows,
    snapshot,
    restore,
    activeCount,
    columns: wiredColumns,
  } = useUrlTableFilters(columns, allRows)

  return (
    <ListPageShell
      title="Stations"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "station",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, controller…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/stations/new">Add station</Link>
          </Button>
        )
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        flexColumn="description"
        tableId="stations"
      />
      <StationDeleteDialog
        station={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
