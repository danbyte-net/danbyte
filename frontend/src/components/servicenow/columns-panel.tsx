import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ServiceNowColumns } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { FormSelect } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { buildServiceNowFieldColumns } from "@/components/columns/servicenow-columns"

/** integrations/servicenow_client.py INVENTORY_TABLES. */
const TABLES = [
  { value: "cmdb_ci_netgear", label: "Network gear" },
  { value: "cmdb_ci_server", label: "Servers" },
  { value: "cmn_location", label: "Locations" },
  { value: "cmdb_model", label: "Models" },
  { value: "core_company", label: "Companies" },
  { value: "alm_hardware", label: "Hardware assets" },
]

/** The columns of one ServiceNow table, read live. */
export function ServiceNowColumnsPanel({ id }: { id: string }) {
  const [table, setTable] = useState(TABLES[0].value)
  const q = useQuery({
    queryKey: ["servicenow-columns", id, table],
    queryFn: () =>
      api<ServiceNowColumns>(
        `/api/servicenow-connections/${id}/columns/?${new URLSearchParams({ table })}`
      ),
    // Each read is several calls to ServiceNow, against its rate limit.
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  })
  const columns = useMemo(() => buildServiceNowFieldColumns(), [])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-64">
          <FormSelect
            label="Table"
            value={table}
            onChange={(v) => setTable(v ?? TABLES[0].value)}
            options={TABLES}
          />
        </div>
        {q.data && !q.data.definitions_read && (
          <Badge variant="warning" className="mb-2">
            Definitions not readable
          </Badge>
        )}
      </div>
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : q.data.columns.length === 0 ? (
        <EmptyState title="No columns." />
      ) : (
        <DataTable
          data={q.data.columns}
          columns={columns}
          flexColumn="samples"
          tableId="servicenow-columns"
          embedded
          searchable
          searchPlaceholder="Filter columns…"
        />
      )}
    </div>
  )
}
