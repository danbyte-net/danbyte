import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useMemo, useState } from "react"

import { apiAll } from "@/lib/api-all"
import type { TrayType } from "@/lib/api"
import { useUrlSearch } from "@/lib/url-filters"
import { objCan, useMe } from "@/lib/use-me"
import { buildTrayTypeColumns } from "@/components/columns/tray-type-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { TableActions } from "@/components/table-actions"
import { TrayTypeDeleteDialog } from "@/components/tray-type-delete-dialog"
import { Button } from "@/components/ui/button"

export const Route = createFileRoute("/tray-types/")({
  component: TrayTypesPage,
})

function TrayTypesPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<TrayType | null>(null)
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("traytype", "add")
  const canEdit = canDo("traytype", "change")
  const canDelete = canDo("traytype", "delete")

  const query = useQuery({
    queryKey: ["tray-types", "list", q],
    queryFn: () =>
      apiAll<TrayType>(
        `/api/tray-types/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })
  const rows = query.data?.results ?? []
  const columns = useMemo(
    () =>
      buildTrayTypeColumns({
        humanIds,
        actions: {
          editTo: "/tray-types/$id/edit",
          editParams: (t) => ({ id: t.id }),
          canEdit: (t) => objCan(t, "change", canEdit),
          onDelete: setDeleting,
          canDelete: (t) => objCan(t, "delete", canDelete),
        },
      }),
    [canEdit, canDelete, humanIds]
  )
  return (
    <ListPageShell
      title="Tray types"
      count={query.data ? rows.length : undefined}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, kind…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/tray-types/new">Add tray type</Link>
          </Button>
        )
      }
      actions={<TableActions ioType="traytype" />}
      query={query}
    >
      {rows.length === 0 && !q ? (
        <EmptyState title="No tray types yet." />
      ) : (
        <DataTable
          data={rows}
          total={query.data?.count}
          columns={columns}
          flexColumn="description"
          tableId="tray-types"
        />
      )}
      <TrayTypeDeleteDialog
        type={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
