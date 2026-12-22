import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useMemo, useState } from "react"

import type { Blueprint } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { SafeBulkDeleteBar } from "@/components/safe-bulk-delete-bar"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildBlueprintColumns } from "@/components/columns/blueprint-columns"
import { BlueprintDeleteDialog } from "@/components/blueprints/blueprint-delete-dialog"
import { DeployBlueprintButton } from "@/components/blueprints/deploy-button"
import { ImportBlueprintButton } from "@/components/blueprints/import-dialog"
import { CaptureBlueprintDialog } from "@/components/blueprints/capture-dialog"

// Blueprints (#542): a site's worth of racks, devices, cabling and
// addressing, described once and deployed at a site.

export const Route = createFileRoute("/blueprints/")({
  component: BlueprintsPage,
})

export function BlueprintsPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Blueprint | null>(null)
  const [selected, setSelected] = useState<Blueprint[]>([])
  const [capturing, setCapturing] = useState(false)
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("blueprint", "add")
  const canEdit = canDo("blueprint", "change")
  const canDelete = canDo("blueprint", "delete")

  const query = useQuery({
    queryKey: ["blueprints", q],
    queryFn: () =>
      apiAll<Blueprint>(
        `/api/blueprints/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })
  const rows = query.data?.results ?? []
  const onDelete = useCallback((b: Blueprint) => setDeleting(b), [])
  const columns = useMemo(
    () =>
      buildBlueprintColumns({
        selection: canDelete,
        humanIds,
        actions: {
          editTo: "/blueprints/$id/edit",
          editParams: (b) => ({ id: b.id }),
          canEdit: () => canEdit,
          onDelete,
          canDelete: () => canDelete,
        },
      }),
    [onDelete, canEdit, canDelete, humanIds]
  )
  const {
    rail,
    filteredRows,
    snapshot,
    restore,
    activeCount,
    columns: wiredColumns,
  } = useUrlTableFilters(columns, rows)

  return (
    <ListPageShell
      title="Blueprints"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "blueprint",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, description…",
      }}
      actions={
        <>
          <Button variant="outline" size="sm" asChild>
            <Link to="/blueprint-deployments">Deployments</Link>
          </Button>
          <DeployBlueprintButton variant="outline" />
          {canAdd && <ImportBlueprintButton />}
          {canAdd && (
            <Button
              writes="POST /api/blueprints/capture/"
              size="sm"
              variant="outline"
              onClick={() => setCapturing(true)}
            >
              Save a site
            </Button>
          )}
        </>
      }
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/blueprints/new">Add blueprint</Link>
          </Button>
        )
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        onSelectedRowsChange={setSelected}
        selectedRows={selected}
        flexColumn="description"
        tableId="blueprints"
      />
      <BlueprintDeleteDialog
        blueprint={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
      <CaptureBlueprintDialog open={capturing} onOpenChange={setCapturing} />
      <SafeBulkDeleteBar
        selected={selected}
        endpoint="/api/blueprints/"
        noun={["blueprint", "blueprints"]}
        invalidate={[["blueprints"]]}
        onCleared={() => setSelected([])}
      />
    </ListPageShell>
  )
}
