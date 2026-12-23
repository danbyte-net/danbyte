import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { CatalystChange } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { batches } from "@/lib/bulk-batches"
import { FilterPanelScope } from "@/components/filter-panel"
import { buildCatalystChangeColumns } from "@/components/columns/catalyst-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { useReviewAccept } from "@/components/integrations/accepting"
import type { ReviewAccepting } from "@/components/integrations/accepting"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { useTableFilters } from "@/components/table-filters"
import { Button } from "@/components/ui/button"
import { CatalystAcceptDialog } from "./accept-dialog"

import { CatalystChangeDialog } from "./change-dialog"
import { refreshCatalyst } from "./refresh"

/** MAX_BULK in integrations/catalyst_api.py. */
const PER_CALL = 50

export function useCatalystChangeCounts(id: string, enabled = true) {
  return useQuery({
    queryKey: ["catalyst-changes", id, "counts"],
    queryFn: () =>
      api<{ open: number; ignored: number }>(
        `/api/catalyst-changes/counts/?connection=${id}`
      ),
    enabled,
  })
}

/** Rows an accept in bulk can take: nothing to choose, nothing gone. */
const isReady = (c: CatalystChange) =>
  !c.needs_choice && c.kind !== "ambiguous" && c.kind !== "missing"

/** The changes a run proposed. Nothing reaches the inventory before it is
 * accepted here. */
export function CatalystReview({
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
  const [selected, setSelected] = useState<CatalystChange[]>([])
  const [openId, setOpenId] = useState<string | null>(null)
  const [asking, setAsking] = useState<CatalystChange[] | null>(null)
  const ignored = view === "ignored"
  const counts = useCatalystChangeCounts(id)
  const q = useQuery({
    queryKey: ["catalyst-changes", id, view],
    queryFn: () =>
      apiAll<CatalystChange>(
        `/api/catalyst-changes/?connection=${id}${ignored ? "&ignored=1" : ""}`
      ),
  })
  const { accept, rows, pending, only, onlyChip, progress } = useReviewAccept(
    "catalyst",
    id,
    q.data?.results,
    accepting
  )
  const columns = useMemo(
    () =>
      buildCatalystChangeColumns({ selectable: canChange, accepting: pending }),
    [canChange, pending]
  )
  const done = () => {
    setSelected([])
    refreshCatalyst(qc)
  }

  const move = useMutation({
    mutationFn: async (picked: CatalystChange[]) => {
      for (const batch of batches(picked, PER_CALL))
        await api(
          `/api/catalyst-changes/${ignored ? "restore" : "ignore"}-selected/`,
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
  const ready = useMemo(() => filteredRows.filter(isReady), [filteredRows])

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
        {progress ? (
          <div className="ml-auto flex items-center gap-2">{progress}</div>
        ) : (
          canChange && (
            <div className="ml-auto flex items-center gap-2">
              {selected.length > 0 ? (
                <>
                  <span className="text-xs text-muted-foreground">
                    {selected.length.toLocaleString()} selected
                  </span>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    writes="POST /api/catalyst-changes/{}-selected/"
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
                      size="sm"
                      disabled={busy}
                      writes="POST /api/catalyst-changes/module-models/"
                      onClick={() => setAsking(selected)}
                    >
                      Accept
                    </Button>
                  )}
                </>
              ) : (
                !ignored &&
                ready.length > 0 && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    writes="POST /api/catalyst-changes/module-models/"
                    onClick={() => setAsking(ready)}
                  >
                    Accept {ready.length.toLocaleString()} ready
                  </Button>
                )
              )}
            </div>
          )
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
                tableId="catalyst-changes"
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
        <CatalystChangeDialog
          id={openId}
          canChange={canChange && !pending.has(openId)}
          onClose={() => setOpenId(null)}
        />
      )}
      {asking && (
        <CatalystAcceptDialog
          rows={asking}
          description={
            asking === selected
              ? "Those that need a choice stay in the list."
              : filteredRows.length < rows.length
                ? "Those the filters show that need no choice."
                : "All that need no choice. Filter by site to accept one site at a time."
          }
          onClose={() => setAsking(null)}
          onAccept={(modules) => {
            setAsking(null)
            setSelected([])
            accept.mutate({
              ids: asking.map((c) => c.id),
              body: { modules },
            })
          }}
        />
      )}
    </div>
  )
}
