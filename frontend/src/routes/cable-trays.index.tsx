import { createFileRoute, Link } from "@tanstack/react-router"
import { useCallback, useMemo, useState } from "react"

import type { CableTrayRow } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { useUrlSearch } from "@/lib/url-filters"
import { objCan, useMe } from "@/lib/use-me"
import { CableTrayDeleteDialog } from "@/components/cable-tray-delete-dialog"
import { useWhyWrite } from "@/components/change-sets/write-gate"
import { buildCableTrayColumns } from "@/components/columns/cable-tray-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { SafeBulkEditBar } from "@/components/safe-bulk-edit-bar"
import { TableActions } from "@/components/table-actions"
import { wireFacetColumns } from "@/components/table-filters"
import { Button } from "@/components/ui/button"
import { useTrayFill } from "@/components/use-tray-fill"

export const Route = createFileRoute("/cable-trays/")({
  component: CableTraysPage,
})

const FACETS = ["tray_type", "floor_plan", "site", "level", "kind"]
const NOUN: [string, string] = ["cable tray", "cable trays"]

/** Trays are drawn on a floor plan, so adding one goes there. */
function DrawTray({ variant }: { variant?: "outline" }) {
  return (
    <Button size="sm" variant={variant} asChild>
      <Link to="/floorplans">Draw a tray on a floor plan</Link>
    </Button>
  )
}

function CableTraysPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<CableTrayRow | null>(null)
  const [selected, setSelected] = useState<CableTrayRow[]>([])
  const clearSelected = useCallback(() => setSelected([]), [])
  const { canDo } = useMe()
  // No change set takes a tray: it belongs to a drawing.
  const outside = !!useWhyWrite("PATCH /api/floor-plan-trays/{}/")
  const canEdit = canDo("floorplantray", "change") && !outside
  const canDelete = canDo("floorplantray", "delete") && !outside
  const canDraw = canDo("floorplantray", "add") && canDo("floorplan", "view")

  const facetColumns = useMemo(() => buildCableTrayColumns(), [])
  const list = useServerList<CableTrayRow>({
    endpoint: "/api/floor-plan-trays/",
    queryKey: "cable-trays",
    columns: facetColumns,
    facets: FACETS,
    savedViews: "floorplantray",
  })
  const { query, rows, selectedValues, toggleValue } = list
  const fill = useTrayFill(rows)
  const built = useMemo(
    () =>
      buildCableTrayColumns({
        selection: canEdit || canDelete,
        fill,
        actions: {
          editTo: "/cable-trays/$id/edit",
          editParams: (t) => ({ id: t.id }),
          canEdit: (t) => canEdit && objCan(t, "change", canEdit),
          onDelete: setDeleting,
          canDelete: (t) => canDelete && objCan(t, "delete", canDelete),
        },
      }),
    [canEdit, canDelete, fill]
  )
  const columns = useMemo(
    () => wireFacetColumns(built, selectedValues, toggleValue),
    [built, selectedValues, toggleValue]
  )
  const empty =
    !!query.data &&
    list.total === 0 &&
    !q &&
    FACETS.every((f) => !selectedValues(f).size)

  return (
    <ListPageShell
      title="Cable trays"
      count={query.data ? list.total : undefined}
      rail={list.rail}
      savedViews={list.savedViews}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, type, floor plan…",
      }}
      add={canDraw && <DrawTray />}
      actions={<TableActions ioType="floorplantray" />}
      query={query}
    >
      {empty ? (
        <EmptyState title="No cable trays yet.">
          {canDraw && (
            <div className="pt-2">
              <DrawTray variant="outline" />
            </div>
          )}
        </EmptyState>
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          {...list.tableProps}
          flexColumn="description"
          tableId="cable-trays"
          onSelectedRowsChange={canEdit || canDelete ? setSelected : undefined}
          selectedRows={canEdit || canDelete ? selected : undefined}
        />
      )}
      <SafeBulkEditBar
        selected={selected}
        endpoint="/api/floor-plan-trays/"
        noun={NOUN}
        invalidate={[
          ["cable-trays"],
          ["cable-tray"],
          ["tray-fill"],
          ["tray-types"],
          ["tray-type"],
          ["floor-plan-contents"],
          ["floor-plan-scene"],
        ]}
        onCleared={clearSelected}
        canEdit={canEdit}
        canDelete={canDelete}
        ioType="floorplantray"
      />
      <CableTrayDeleteDialog
        tray={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
