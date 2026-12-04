import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { type Rack } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildRackColumns } from "@/components/columns/rack-columns"
import { ListPageShell } from "@/components/list-page-shell"
import { useUrlTableFilters } from "@/components/table-filters"
import { RackDeleteDialog } from "@/components/rack-delete-dialog"
import { SafeBulkDeleteBar } from "@/components/safe-bulk-delete-bar"
import { PrintLabelButton } from "@/components/print-label-button"
import { BulkExport } from "@/components/bulk-export"
import { WITH_PORTS } from "@/lib/port-utilization"
import { useMe } from "@/lib/use-me"
import { layoutShows, useTablePreference } from "@/lib/use-table-preference"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/racks/")({ component: RacksPage })

function RacksPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Rack | null>(null)
  const [selectedRows, setSelectedRows] = useState<Rack[]>([])
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("rack", "add")
  const canEdit = canDo("rack", "change")
  const canDelete = canDo("rack", "delete")

  // The Ports and Panel ports columns read `?include=ports`: asked for only
  // while the layout shows one of them, as counting costs a few queries.
  const layout = useTablePreference("racks")
  const withPorts =
    layoutShows(layout, "ports") || layoutShows(layout, "panel_ports")
  const query = useQuery({
    queryKey: withPorts ? ["racks", q, WITH_PORTS] : ["racks", q],
    queryFn: () =>
      apiAll<Rack>(
        `/api/racks/?${new URLSearchParams({
          search: q,
          ...(withPorts ? { include: "ports" } : {}),
        }).toString()}`
      ),
    // Ticking Ports keeps the rows on screen while they come back with it.
    placeholderData: (prev, prevQuery) =>
      prevQuery?.queryKey[1] === q ? prev : undefined,
  })

  const handleDelete = useCallback((r: Rack) => setDeleting(r), [])
  const columns = useMemo<ColumnDef<Rack>[]>(
    () =>
      buildRackColumns({
        // "width"/"used" are the embedded rack pane's compact pair; this page
        // shows the fuller height / devices / utilisation trio instead.
        omit: ["width", "used"],
        selection: true,
        humanIds,
        actions: {
          editTo: "/racks/$id/edit",
          editParams: (r) => ({ id: r.id }),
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
      title="Racks"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "rack",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, facility ID…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/racks/new">Add rack</Link>
          </Button>
        )
      }
      actions={
        <>
          <TableActions ioType="rack" />
          <Button size="sm" variant="outline" asChild>
            <Link to="/racks/elevations">Elevations</Link>
          </Button>
        </>
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        onSelectedRowsChange={setSelectedRows}
        flexColumn="description"
        tableId="racks"
      />
      {/* The server re-checks every row: a rack that still holds devices
          stays, as with a single delete. */}
      <SafeBulkDeleteBar
        selected={selectedRows}
        endpoint="/api/racks/"
        noun={["rack", "racks"]}
        invalidate={[["racks"], ["racks-picker"]]}
        onCleared={() => setSelectedRows([])}
        canDelete={canDelete}
        actions={
          <>
            <PrintLabelButton
              objectType="rack"
              ids={selectedRows.map((r) => r.id)}
              label={`Print labels (${selectedRows.length})`}
              variant="ghost"
            />
            <BulkExport ioType="rack" ids={selectedRows.map((r) => r.id)} />
          </>
        }
      />
      <RackDeleteDialog
        rack={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
