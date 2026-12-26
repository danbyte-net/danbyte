import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { ServiceNowChange } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { batches } from "@/lib/bulk-batches"
import { FilterPanelScope } from "@/components/filter-panel"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { useReviewAccept } from "@/components/integrations/accepting"
import type { ReviewAccepting } from "@/components/integrations/accepting"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { useTableFilters } from "@/components/table-filters"
import { buildServiceNowChangeColumns } from "@/components/columns/servicenow-import-columns"
import { ServiceNowChangeDialog, refreshServiceNow } from "./change-dialog"

/** MAX_BULK in integrations/servicenow_import_api.py. */
const PER_CALL = 100

interface Counts {
  open: number
  ignored: number
}

export function useServiceNowChangeCounts(id: string, enabled = true) {
  return useQuery({
    queryKey: ["servicenow-changes", id, "counts"],
    queryFn: () =>
      api<Counts>(`/api/servicenow-changes/counts/?connection=${id}`),
    enabled,
  })
}

/** The changes a run proposed. Nothing reaches the inventory before it is
 * accepted here. */
export function ServiceNowReview({
  id,
  canChange,
  accepting = {},
}: {
  id: string
  canChange: boolean
  accepting?: ReviewAccepting
}) {
  const qc = useQueryClient()
  const [view, setView] = useState<"open" | "ignored">("open")
  const [selected, setSelected] = useState<ServiceNowChange[]>([])
  const [openId, setOpenId] = useState<string | null>(null)
  const ignored = view === "ignored"
  const counts = useServiceNowChangeCounts(id)
  const q = useQuery({
    queryKey: ["servicenow-changes", id, view],
    queryFn: () =>
      apiAll<ServiceNowChange>(
        `/api/servicenow-changes/?connection=${id}${ignored ? "&ignored=1" : ""}`
      ),
  })
  const { accept, rows, pending, only, onlyChip, progress } = useReviewAccept(
    "servicenow",
    id,
    q.data?.results,
    accepting
  )
  const columns = useMemo(
    () =>
      buildServiceNowChangeColumns({
        selectable: canChange,
        accepting: pending,
      }),
    [canChange, pending]
  )
  const done = () => {
    setSelected([])
    refreshServiceNow(qc)
  }

  const move = useMutation({
    mutationFn: async (picked: ServiceNowChange[]) => {
      for (const batch of batches(picked, PER_CALL))
        await api(
          `/api/servicenow-changes/${ignored ? "restore" : "ignore"}-selected/`,
          {
            method: "POST",
            body: JSON.stringify({ ids: batch.map((c) => c.id) }),
          }
        )
    },
    onError: (e) => apiErrorToast(e),
    onSettled: done,
  })
  const busy = accept.isPending || move.isPending
  const {
    rail,
    columns: wiredColumns,
    filteredRows,
    restore,
  } = useTableFilters(columns, rows)
  // Other rows were asked for: nothing may hide them.
  useEffect(() => {
    if (!only) return
    setView("open")
    setSelected([])
    restore({})
  }, [only, restore])

  return (
    <div className="space-y-3">
      <div className="flex min-h-8 flex-wrap items-center gap-2">
        <SegmentedTabs
          label="Review"
          value={view}
          onValueChange={(v) => {
            setView(v)
            setSelected([])
          }}
          items={[
            { value: "open", label: "Open", count: counts.data?.open },
            { value: "ignored", label: "Ignored", count: counts.data?.ignored },
          ]}
        />
        {onlyChip}
        {progress && (
          <div className="ml-auto flex items-center gap-2">{progress}</div>
        )}
        {!progress && canChange && selected.length > 0 && (
          <div className="ml-auto flex items-center gap-2">
            <span className="text-xs text-muted-foreground">
              {selected.length} selected
            </span>
            <Button
              writes="POST /api/servicenow-changes/{}-selected/"
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => move.mutate(selected)}
            >
              {ignored
                ? move.isPending
                  ? "Restoring…"
                  : "Restore"
                : move.isPending
                  ? "Ignoring…"
                  : "Ignore"}
            </Button>
            {!ignored && (
              <Button
                writes="POST /api/servicenow-changes/accept-selected/"
                size="sm"
                disabled={busy}
                onClick={() => {
                  setSelected([])
                  accept.mutate({ ids: selected.map((c) => c.id) })
                }}
              >
                Accept
              </Button>
            )}
          </div>
        )}
      </div>
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : rows.length === 0 ? (
        <EmptyState
          title={
            ignored
              ? "Nothing ignored."
              : only
                ? "None of them is open any more."
                : "Nothing to review."
          }
        />
      ) : (
        <FilterPanelScope rail={rail} inTable>
          <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
            {rail}
            <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
              <DataTable
                data={filteredRows}
                total={filteredRows.length}
                columns={wiredColumns}
                flexColumn="what"
                tableId="servicenow-changes"
                embedded
                searchable
                searchPlaceholder="Filter changes…"
                selectedRows={selected}
                onSelectedRowsChange={canChange ? setSelected : undefined}
                onRowClick={(r) => setOpenId(r.id)}
                rowClassName={(r) =>
                  pending.has(r.id) ? "text-muted-foreground" : undefined
                }
              />
            </div>
          </div>
        </FilterPanelScope>
      )}
      {openId && (
        <ServiceNowChangeDialog
          id={openId}
          canChange={canChange && !pending.has(openId)}
          onClose={() => setOpenId(null)}
        />
      )}
    </div>
  )
}
