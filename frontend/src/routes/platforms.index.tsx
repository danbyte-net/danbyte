import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useMemo, useState } from "react"

import { type Platform } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildPlatformColumns } from "@/components/columns/platform-columns"
import { useEolSettings } from "@/components/cells/eol-cell"
import { useUrlTableFilters } from "@/components/table-filters"
import { ListPageShell } from "@/components/list-page-shell"
import { PlatformDeleteDialog } from "@/components/platform-delete-dialog"
import { SafeBulkEditBar } from "@/components/safe-bulk-edit-bar"
import { objCan, useMe } from "@/lib/use-me"
import { copyable, LocalCopyRowButton } from "@/components/local-catalog"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/platforms/")({
  component: PlatformsPage,
})

function PlatformsPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Platform | null>(null)
  const [selected, setSelected] = useState<Platform[]>([])
  const { canDo, humanIds, siteSeparation } = useMe()
  const canAdd = canDo("platform", "add")
  const canEdit = canDo("platform", "change")
  const canDelete = canDo("platform", "delete")
  const selectable = canEdit || canDelete
  const canAddLocal = siteSeparation && canAdd

  const query = useQuery({
    queryKey: ["platforms", q],
    queryFn: () =>
      apiAll<Platform>(
        `/api/platforms/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })
  const rows = query.data?.results ?? []

  const handleDelete = useCallback((p: Platform) => setDeleting(p), [])
  const { enabled: eolOn } = useEolSettings()
  const columns = useMemo(
    () =>
      buildPlatformColumns<Platform>({
        selection: selectable,
        humanIds,
        eol: eolOn,
        scope: siteSeparation,
        actions: {
          editTo: "/platforms/$id/edit",
          editParams: (p) => ({ id: p.id }),
          canEdit: (p) => objCan(p, "change", canEdit),
          onDelete: handleDelete,
          canDelete: (p) => objCan(p, "delete", canDelete),
          // A global platform a site editor can't change: copy it instead.
          extra: (p) =>
            copyable(p, objCan(p, "change", canEdit), canAddLocal) ? (
              <LocalCopyRowButton
                endpoint="/api/platforms/"
                entry={p}
                detailTo="/platforms/$id"
                invalidate={[["platforms"], ["platforms-picker"]]}
              />
            ) : null,
        },
      }),
    [
      handleDelete,
      canEdit,
      canDelete,
      selectable,
      humanIds,
      eolOn,
      siteSeparation,
      canAddLocal,
    ]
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
      title="Platforms"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "platform",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, description…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/platforms/new">Add platform</Link>
          </Button>
        )
      }
      actions={
        <>
          <TableActions ioType="platform" />
        </>
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        flexColumn="description"
        tableId="platforms"
        onSelectedRowsChange={selectable ? setSelected : undefined}
        selectedRows={selectable ? selected : undefined}
      />
      <SafeBulkEditBar
        selected={selected}
        endpoint="/api/platforms/"
        noun={["platform", "platforms"]}
        invalidate={[["platforms"]]}
        onCleared={() => setSelected([])}
        canEdit={canEdit}
        canDelete={canDelete}
      />
      <PlatformDeleteDialog
        platform={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
