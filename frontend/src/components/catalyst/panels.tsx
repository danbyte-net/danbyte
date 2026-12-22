import { useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  CatalystLink,
  CatalystRun,
  CatalystUnmatchedModel,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import {
  buildCatalystLinkColumns,
  buildCatalystModelColumns,
  buildCatalystRunColumns,
} from "@/components/columns/catalyst-columns"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { refreshCatalyst } from "./refresh"

/** Which device each controller record is. */
export function CatalystLinksPanel({ id }: { id: string }) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const canDelete = canDo("catalystlink", "delete")
  const [removing, setRemoving] = useState<CatalystLink | null>(null)
  const q = useQuery({
    queryKey: ["catalyst-links", id],
    queryFn: () =>
      apiAll<CatalystLink>(`/api/catalyst-links/?connection=${id}`),
  })
  const remove = useMutation({
    mutationFn: (link: CatalystLink) =>
      api(`/api/catalyst-links/${link.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Unlinked")
      setRemoving(null)
      refreshCatalyst(qc)
    },
    onError: (e) => apiErrorToast(e),
  })
  const columns = useMemo(
    () =>
      buildCatalystLinkColumns({
        actions: canDelete
          ? { onDelete: setRemoving, deleteLabel: "Unlink" }
          : undefined,
      }),
    [canDelete]
  )
  if (q.isPending) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (q.data.results.length === 0)
    return <EmptyState title="No linked devices yet." />
  return (
    <>
      <DataTable
        data={q.data.results}
        total={q.data.count}
        columns={columns}
        flexColumn="name"
        tableId="catalyst-links"
        embedded
        searchable
        searchPlaceholder="Filter devices…"
      />
      <ConfirmDialog
        writes="DELETE /api/catalyst-links/{}/"
        open={removing !== null}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Unlink ${removing?.name ?? ""}?`}
        description="The device stays as it is, here and in Catalyst Center."
        confirmLabel="Unlink"
        pendingLabel="Unlinking…"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </>
  )
}

/** Models no device type of the tenant matches. */
export function CatalystModelsPanel({ id }: { id: string }) {
  const q = useQuery({
    queryKey: ["catalyst-models", id],
    queryFn: () =>
      api<{ results: CatalystUnmatchedModel[] }>(
        `/api/catalyst-connections/${id}/models/`
      ),
  })
  const columns = useMemo(() => buildCatalystModelColumns(), [])
  if (q.isPending) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (q.data.results.length === 0)
    return <EmptyState title="Every model has a device type." />
  return (
    <DataTable
      data={q.data.results}
      columns={columns}
      flexColumn="model"
      tableId="catalyst-models"
      embedded
      searchable
      searchPlaceholder="Filter models…"
    />
  )
}

/** The connection's recent runs, newest first. */
export function CatalystRunsPanel({
  id,
  lastSync,
}: {
  id: string
  /** Refetches when a run ends. */
  lastSync: string | null
}) {
  const q = useQuery({
    queryKey: ["catalyst-runs", id, lastSync],
    queryFn: () =>
      api<{ results: CatalystRun[] }>(`/api/catalyst-connections/${id}/runs/`),
  })
  const columns = useMemo(() => buildCatalystRunColumns(), [])
  if (q.isPending) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (q.data.results.length === 0) return <EmptyState title="No runs yet." />
  return (
    <DataTable
      data={q.data.results}
      columns={columns}
      flexColumn="problems"
      tableId="catalyst-runs"
      embedded
    />
  )
}
