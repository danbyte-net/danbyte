import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { apiAll } from "@/lib/api-all"
import type { CableType } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { buildCableTypeColumns } from "@/components/columns/cable-type-columns"
import { CableTypeDeleteDialog } from "@/components/cable-type-delete-dialog"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { TableActions } from "@/components/table-actions"
import { objCan, useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"

export const Route = createFileRoute("/cable-types/")({
  component: CableTypesPage,
})

function CableTypesPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<CableType | null>(null)
  const { canDo, humanIds, siteSeparation } = useMe()
  const canAdd = canDo("cabletype", "add")
  const canEdit = canDo("cabletype", "change")
  const canDelete = canDo("cabletype", "delete")

  const query = useQuery({
    queryKey: ["cable-types", q],
    queryFn: () =>
      apiAll<CableType>(
        `/api/cable-types/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })
  const rows = query.data?.results ?? []

  const handleDelete = useCallback((t: CableType) => setDeleting(t), [])
  const columns = useMemo<ColumnDef<CableType>[]>(
    () =>
      buildCableTypeColumns({
        humanIds,
        locality: siteSeparation,
        actions: {
          editTo: "/cable-types/$id/edit",
          editParams: (t) => ({ id: t.id }),
          canEdit: (t) => objCan(t, "change", canEdit),
          onDelete: handleDelete,
          canDelete: (t) => objCan(t, "delete", canDelete),
        },
      }),
    [handleDelete, canEdit, canDelete, humanIds, siteSeparation]
  )

  return (
    <ListPageShell
      title="Cable types"
      count={query.data ? rows.length : undefined}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, part number…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/cable-types/new">Add cable type</Link>
          </Button>
        )
      }
      actions={
        <>
          <TableActions ioType="cabletype" />
        </>
      }
      query={query}
    >
      {rows.length === 0 && !q ? (
        <EmptyState title="No cable types yet." />
      ) : (
        <DataTable
          data={rows}
          total={query.data?.count}
          columns={columns}
          flexColumn="description"
          tableId="cable-types"
        />
      )}
      <CableTypeDeleteDialog
        cableType={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
