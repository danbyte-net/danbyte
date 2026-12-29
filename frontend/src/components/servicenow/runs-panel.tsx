import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ServiceNowRun } from "@/lib/api"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { buildServiceNowRunColumns } from "@/components/columns/servicenow-run-columns"

export const serviceNowRunsQuery = (id: string, lastSync: string | null) => ({
  queryKey: ["servicenow-runs", id, lastSync],
  queryFn: () =>
    api<{ results: ServiceNowRun[] }>(
      `/api/servicenow-connections/${id}/runs/`
    ),
})

/** The connection's recent runs, newest first. */
export function ServiceNowRunsPanel({
  id,
  lastSync,
}: {
  id: string
  /** Refetches when a run ends. */
  lastSync: string | null
}) {
  const q = useQuery(serviceNowRunsQuery(id, lastSync))
  const columns = useMemo(() => buildServiceNowRunColumns(), [])
  if (q.isPending) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (q.data.results.length === 0) return <EmptyState title="No runs yet." />
  return (
    <DataTable
      data={q.data.results}
      columns={columns}
      flexColumn="unmatched"
      tableId="servicenow-runs"
      embedded
    />
  )
}
