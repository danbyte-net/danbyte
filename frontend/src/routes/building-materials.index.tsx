import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import type { BuildingMaterial } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildBuildingMaterialColumns } from "@/components/columns/building-material-columns"
import { BuildingMaterialDeleteDialog } from "@/components/building-material-delete-dialog"
import { ListPageShell } from "@/components/list-page-shell"
import { SafeBulkEditBar } from "@/components/safe-bulk-edit-bar"
import { TableActions } from "@/components/table-actions"
import { useUrlTableFilters } from "@/components/table-filters"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/building-materials/")({
  component: BuildingMaterialsPage,
})

function BuildingMaterialsPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<BuildingMaterial | null>(null)
  const [selected, setSelected] = useState<BuildingMaterial[]>([])
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("buildingmaterial", "add")
  const canEdit = canDo("buildingmaterial", "change")
  const canDelete = canDo("buildingmaterial", "delete")

  const query = useQuery({
    queryKey: ["building-materials", q],
    queryFn: () =>
      apiAll<BuildingMaterial>(
        `/api/building-materials/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })

  const handleDelete = useCallback((t: BuildingMaterial) => setDeleting(t), [])
  const selectable = canEdit || canDelete
  const columns = useMemo<ColumnDef<BuildingMaterial>[]>(
    () =>
      buildBuildingMaterialColumns({
        selection: selectable,
        humanIds,
        actions: {
          editTo: "/building-materials/$id/edit",
          editParams: (t) => ({ id: t.id }),
          canEdit: () => canEdit,
          onDelete: handleDelete,
          canDelete: () => canDelete,
        },
      }),
    [handleDelete, selectable, canEdit, canDelete, humanIds]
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
      title="Building materials"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "buildingmaterial",
        filters: { snapshot, restore, activeCount },
      }}
      search={{ value: q, onChange: setQ, placeholder: "Filter…" }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/building-materials/new">Add material</Link>
          </Button>
        )
      }
      actions={
        <>
          <TableActions ioType="buildingmaterial" />
        </>
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        flexColumn="description"
        tableId="building-materials"
        onSelectedRowsChange={selectable ? setSelected : undefined}
        selectedRows={selectable ? selected : undefined}
      />
      <SafeBulkEditBar
        selected={selected}
        endpoint="/api/building-materials/"
        noun={["building material", "building materials"]}
        invalidate={[
          ["building-materials"],
          ["building-materials-picker"],
          ["floor-plan-contents"],
        ]}
        onCleared={() => setSelected([])}
        canEdit={canEdit}
        canDelete={canDelete}
      />
      <BuildingMaterialDeleteDialog
        material={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
