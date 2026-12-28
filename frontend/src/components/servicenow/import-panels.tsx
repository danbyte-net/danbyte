import { useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { ServiceNowLink, ServiceNowUnmatchedModel } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import {
  buildServiceNowLinkColumns,
  buildServiceNowModelColumns,
} from "@/components/columns/servicenow-import-columns"
import { refreshServiceNow } from "./change-dialog"

/** Which device each ServiceNow record is. */
export function ServiceNowLinksPanel({ id }: { id: string }) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const canDelete = canDo("servicenowlink", "delete")
  const [removing, setRemoving] = useState<ServiceNowLink | null>(null)
  const q = useQuery({
    queryKey: ["servicenow-links", id],
    queryFn: () =>
      apiAll<ServiceNowLink>(`/api/servicenow-links/?connection=${id}`),
  })
  const remove = useMutation({
    mutationFn: (link: ServiceNowLink) =>
      api(`/api/servicenow-links/${link.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Unlinked")
      setRemoving(null)
      refreshServiceNow(qc)
    },
    onError: (e) => apiErrorToast(e),
  })
  const columns = useMemo(
    () =>
      buildServiceNowLinkColumns({
        actions: canDelete
          ? { onDelete: setRemoving, deleteLabel: "Unlink" }
          : undefined,
      }),
    [canDelete]
  )
  if (q.isPending) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (q.data.results.length === 0)
    return <EmptyState title="No linked records yet." />
  return (
    <>
      <DataTable
        data={q.data.results}
        total={q.data.count}
        columns={columns}
        flexColumn="name"
        tableId="servicenow-links"
        embedded
        searchable
        searchPlaceholder="Filter records…"
      />
      <ConfirmDialog
        writes="DELETE /api/servicenow-links/{}/"
        open={removing !== null}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Unlink ${removing?.name ?? ""}?`}
        description="The device and the ServiceNow record stay as they are."
        confirmLabel="Unlink"
        pendingLabel="Unlinking…"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </>
  )
}

export const serviceNowModelsQuery = (id: string) => ({
  queryKey: ["servicenow-models", id],
  queryFn: () =>
    api<{ results: ServiceNowUnmatchedModel[] }>(
      `/api/servicenow-connections/${id}/models/`
    ),
})

/** Models no device type of the tenant matches. */
export function ServiceNowModelsPanel({ id }: { id: string }) {
  const q = useQuery(serviceNowModelsQuery(id))
  const columns = useMemo(() => buildServiceNowModelColumns(), [])
  if (q.isPending) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (q.data.results.length === 0)
    return <EmptyState title="Every model has a device type." />
  return (
    <DataTable
      data={q.data.results}
      columns={columns}
      flexColumn="model"
      tableId="servicenow-models"
      embedded
      searchable
      searchPlaceholder="Filter models…"
    />
  )
}
