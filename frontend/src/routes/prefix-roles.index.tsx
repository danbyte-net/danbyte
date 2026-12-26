import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import type { PrefixRole } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildPrefixRoleColumns } from "@/components/columns/prefix-role-columns"
import { PrefixRoleDeleteDialog } from "@/components/prefix-role-delete-dialog"
import { ListPageShell } from "@/components/list-page-shell"
import { TableActions } from "@/components/table-actions"
import { useUrlTableFilters } from "@/components/table-filters"
import { useMe, objCan } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/prefix-roles/")({
  component: PrefixRolesPage,
})

function PrefixRolesPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<PrefixRole | null>(null)
  const { canDo, siteSeparation } = useMe()
  const canAdd = canDo("prefixrole", "add")
  const canEdit = canDo("prefixrole", "change")
  const canDelete = canDo("prefixrole", "delete")

  const query = useQuery({
    queryKey: ["prefix-roles", q],
    queryFn: () =>
      apiAll<PrefixRole>(
        `/api/prefix-roles/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })

  const handleDelete = useCallback((r: PrefixRole) => setDeleting(r), [])
  const columns = useMemo<ColumnDef<PrefixRole>[]>(
    () =>
      buildPrefixRoleColumns({
        selection: true,
        scope: siteSeparation,
        actions: {
          editTo: "/prefix-roles/$id/edit",
          editParams: (r) => ({ id: r.id }),
          canEdit: (r) => objCan(r, "change", canEdit),
          onDelete: handleDelete,
          canDelete: (r) => objCan(r, "delete", canDelete),
        },
      }),
    [handleDelete, canEdit, canDelete, siteSeparation]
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
      title="Prefix roles"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "prefixrole",
        filters: { snapshot, restore, activeCount },
      }}
      search={{ value: q, onChange: setQ, placeholder: "Filter…" }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/prefix-roles/new">Add role</Link>
          </Button>
        )
      }
      actions={<TableActions ioType="prefixrole" />}
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        flexColumn="description"
        tableId="prefix-roles"
      />
      <PrefixRoleDeleteDialog
        role={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
