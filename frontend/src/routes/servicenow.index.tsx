import { useMemo, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { Plug, Plus } from "lucide-react"

import type { ServiceNowConnection } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { buildServiceNowConnectionColumns } from "@/components/columns/servicenow-columns"
import { ServiceNowConnectionDialog } from "@/components/servicenow/connection-dialog"
import { ServiceNowDeleteDialog } from "@/components/servicenow/delete-dialog"
import { useServiceNowTest } from "@/components/servicenow/use-connection-test"

export const Route = createFileRoute("/servicenow/")({
  component: ServiceNowPage,
})

export function ServiceNowPage() {
  const { canDo } = useMe()
  const canAdd = canDo("servicenowconnection", "add")
  const canEdit = canDo("servicenowconnection", "change")
  const canDelete = canDo("servicenowconnection", "delete")
  const [q, setQ] = useUrlSearch()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<ServiceNowConnection | null>(null)
  const [deleting, setDeleting] = useState<ServiceNowConnection | null>(null)
  const {
    mutate: runTest,
    isPending,
    variables: testingId,
  } = useServiceNowTest()

  const query = useQuery({
    queryKey: ["servicenow-connections", q],
    queryFn: () =>
      apiAll<ServiceNowConnection>(
        `/api/servicenow-connections/?${new URLSearchParams({ search: q })}`
      ),
  })
  const rows = query.data?.results ?? []

  const columns = useMemo(
    () =>
      buildServiceNowConnectionColumns({
        actions: {
          onEdit: canEdit ? setEditing : undefined,
          onDelete: canDelete ? setDeleting : undefined,
          extra: (r) => {
            if (!canEdit) return null
            const testing = isPending && testingId === r.id
            return (
              <Button
                writes="POST /api/servicenow-connections/{}/test/"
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
      title="ServiceNow"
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
        <EmptyState title="No ServiceNow connections yet." />
      ) : (
        <DataTable
          data={rows}
          total={query.data?.count}
          columns={columns}
          flexColumn="instance"
          tableId="servicenow-connections"
        />
      )}
      {creating && <ServiceNowConnectionDialog onOpenChange={setCreating} />}
      {editing && (
        <ServiceNowConnectionDialog
          connection={editing}
          onOpenChange={(o) => !o && setEditing(null)}
        />
      )}
      {deleting && (
        <ServiceNowDeleteDialog
          connection={deleting}
          onClose={() => setDeleting(null)}
        />
      )}
    </ListPageShell>
  )
}
