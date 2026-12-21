import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { type DeviceRole } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { useUrlTableFilters } from "@/components/table-filters"
import { ListPageShell } from "@/components/list-page-shell"
import { buildDeviceRoleColumns } from "@/components/columns/device-role-columns"
import { DeviceRoleDeleteDialog } from "@/components/device-role-delete-dialog"
import { objCan, useMe } from "@/lib/use-me"
import { copyable, LocalCopyRowButton } from "@/components/local-catalog"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/device-roles/")({
  component: DeviceRolesPage,
})

function DeviceRolesPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<DeviceRole | null>(null)
  const { canDo, humanIds, siteSeparation } = useMe()
  const canAdd = canDo("devicerole", "add")
  const canEdit = canDo("devicerole", "change")
  const canDelete = canDo("devicerole", "delete")
  const canAddLocal = siteSeparation && canAdd

  const query = useQuery({
    queryKey: ["device-roles", q],
    queryFn: () =>
      apiAll<DeviceRole>(
        `/api/device-roles/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })
  const rows = query.data?.results ?? []

  const handleDelete = useCallback((r: DeviceRole) => setDeleting(r), [])
  const columns = useMemo<ColumnDef<DeviceRole>[]>(
    () =>
      buildDeviceRoleColumns<DeviceRole>({
        selection: true,
        humanIds,
        scope: siteSeparation,
        actions: {
          editTo: "/device-roles/$id/edit",
          editParams: (r) => ({ id: r.id }),
          canEdit: (r) => objCan(r, "change", canEdit),
          onDelete: handleDelete,
          canDelete: (r) => objCan(r, "delete", canDelete),
          // A global role a site editor can't change: copy it instead.
          extra: (r) =>
            copyable(r, objCan(r, "change", canEdit), canAddLocal) ? (
              <LocalCopyRowButton
                endpoint="/api/device-roles/"
                entry={r}
                detailTo="/device-roles/$id"
                invalidate={[["device-roles"], ["device-roles-picker"]]}
              />
            ) : null,
        },
      }),
    [handleDelete, canEdit, canDelete, humanIds, siteSeparation, canAddLocal]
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
      title="Device roles"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "devicerole",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/device-roles/new">Add role</Link>
          </Button>
        )
      }
      actions={
        <>
          <TableActions ioType="devicerole" />
        </>
      }
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        flexColumn="description"
        tableId="device-roles"
      />
      <DeviceRoleDeleteDialog
        role={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
