import { useMemo, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { Plug, Plus } from "lucide-react"

import type { CatalystConnection } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { buildCatalystConnectionColumns } from "@/components/columns/catalyst-columns"
import { CatalystConnectionDialog } from "@/components/catalyst/connection-dialog"
import { CatalystDeleteDialog } from "@/components/catalyst/delete-dialog"
import { useCatalystTest } from "@/components/catalyst/use-connection-test"

export const Route = createFileRoute("/catalyst/")({
  component: CatalystPage,
})

export function CatalystPage() {
  const { canDo } = useMe()
  const canAdd = canDo("catalystconnection", "add")
  const canEdit = canDo("catalystconnection", "change")
  const canDelete = canDo("catalystconnection", "delete")
  const [q, setQ] = useUrlSearch()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<CatalystConnection | null>(null)
  const [deleting, setDeleting] = useState<CatalystConnection | null>(null)
  const { mutate: runTest, isPending, variables: testingId } = useCatalystTest()

  const query = useQuery({
    queryKey: ["catalyst-connections", q],
    queryFn: () =>
      apiAll<CatalystConnection>(
        `/api/catalyst-connections/?${new URLSearchParams({ search: q })}`
      ),
  })
  const rows = query.data?.results ?? []

  const columns = useMemo(
    () =>
      buildCatalystConnectionColumns({
        actions: {
          onEdit: canEdit ? setEditing : undefined,
          onDelete: canDelete ? setDeleting : undefined,
          extra: (r) => {
            if (!canEdit) return null
            const testing = isPending && testingId === r.id
            return (
              <Button
                writes="POST /api/catalyst-connections/{}/test/"
                variant="ghost"
                size="sm"
                className="h-7 px-2 text-xs"
                disabled={testing}
                onClick={() => runTest(r.id)}
              >
                <Plug className="h-3.5 w-3.5" />
                {testing ? "Testing…" : "Test"}
              </Button>
            )
          },
        },
      }),
    [canEdit, canDelete, runTest, isPending, testingId]
  )

  return (
    <ListPageShell
      title="Catalyst Center"
      count={query.data ? rows.length : undefined}
      query={query}
      search={{ value: q, onChange: setQ, placeholder: "Filter connections…" }}
      add={
        canAdd && (
          <Button size="sm" onClick={() => setCreating(true)}>
            <Plus className="h-3.5 w-3.5" /> Add connection
          </Button>
        )
      }
    >
      {rows.length === 0 && query.data && !q ? (
        <EmptyState title="No Catalyst Center connections yet." />
      ) : (
        <DataTable
          data={rows}
          total={query.data?.count}
          columns={columns}
          flexColumn="address"
          tableId="catalyst-connections"
        />
      )}
      {creating && <CatalystConnectionDialog onOpenChange={setCreating} />}
      {editing && (
        <CatalystConnectionDialog
          connection={editing}
          onOpenChange={(o) => !o && setEditing(null)}
        />
      )}
      {deleting && (
        <CatalystDeleteDialog
          connection={deleting}
          onClose={() => setDeleting(null)}
        />
      )}
    </ListPageShell>
  )
}
