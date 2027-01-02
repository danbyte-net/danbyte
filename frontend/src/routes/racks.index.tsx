import { createFileRoute, Link } from "@tanstack/react-router"
import { AddFromPack } from "@/components/add-from-pack"
import { TableActions } from "@/components/table-actions"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { type Rack } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildRackColumns } from "@/components/columns/rack-columns"
import { ListPageShell } from "@/components/list-page-shell"
import { wireFacetColumns } from "@/components/table-filters"
import { RackDeleteDialog } from "@/components/rack-delete-dialog"
import { SafeBulkDeleteBar } from "@/components/safe-bulk-delete-bar"
import { PrintLabelButton } from "@/components/print-label-button"
import { BulkExport } from "@/components/bulk-export"
import { WITH_PORTS } from "@/lib/port-utilization"
import { useMe } from "@/lib/use-me"
import { layoutShows, useTablePreference } from "@/lib/use-table-preference"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/racks/")({ component: RacksPage })

/** The rail's facets, counted and filtered by the server over every rack
 * (api/list_specs.py). */
const RACK_FACETS = ["site", "role", "status", "cooling", "tags"]
// "width"/"used" are the embedded rack pane's compact pair; this page shows
// the fuller height / devices / utilisation trio instead.
const OMIT = ["width", "used"] as const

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

  // One page at a time from the server (#549).
  const facetColumns = useMemo(
    () => buildRackColumns<Rack>({ omit: [...OMIT] }),
    []
  )
  const list = useServerList<Rack>({
    endpoint: "/api/racks/",
    queryKey: "racks",
    columns: facetColumns,
    facets: RACK_FACETS,
    savedViews: "rack",
    include: withPorts ? ["ports"] : undefined,
    pageKeyTail: withPorts ? WITH_PORTS : undefined,
  })
  const { query, rows, selectedValues, toggleValue } = list

  const handleDelete = useCallback((r: Rack) => setDeleting(r), [])
  // Built without the rail's selection, so a facet ticked leaves the rows be.
  const built = useMemo<ColumnDef<Rack>[]>(
    () =>
      buildRackColumns<Rack>({
        omit: [...OMIT],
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
  const columns = useMemo(
    () => wireFacetColumns(built, selectedValues, toggleValue),
    [built, selectedValues, toggleValue]
  )
  // A rack ticked on another page comes up as its id alone (Select all):
  // every bulk action reads the ids.
  const ids = useMemo(() => selectedRows.map((r) => r.id), [selectedRows])

  return (
    <ListPageShell
      title="Racks"
      count={query.data ? list.total : undefined}
      rail={list.rail}
      savedViews={list.savedViews}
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
          <AddFromPack />
          <Button size="sm" variant="outline" asChild>
            <Link to="/racks/elevations">Elevations</Link>
          </Button>
        </>
      }
      query={query}
    >
      <DataTable
        data={rows}
        columns={columns}
        {...list.tableProps}
        onSelectedRowsChange={setSelectedRows}
        selectedRows={selectedRows}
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
              ids={ids}
              label={`Print labels (${ids.length})`}
              variant="ghost"
            />
            <BulkExport ioType="rack" ids={ids} />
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
