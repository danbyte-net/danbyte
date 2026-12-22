import { useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { ServiceNowBulkResult, ServiceNowChange } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { batches } from "@/lib/bulk-batches"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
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

const plural = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`

/** The changes a run proposed. Nothing reaches the inventory before it is
 * accepted here. */
export function ServiceNowReview({
  id,
  canChange,
}: {
  id: string
  canChange: boolean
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
  const columns = useMemo(
    () => buildServiceNowChangeColumns({ selectable: canChange }),
    [canChange]
  )
  const done = () => {
    setSelected([])
    refreshServiceNow(qc)
  }

  const accept = useMutation({
    mutationFn: async (rows: ServiceNowChange[]) => {
      // New sites first: the devices in later batches may wait for them.
      const ordered = [...rows].sort(
        (a, b) => Number(b.kind === "site") - Number(a.kind === "site")
      )
      const sum: ServiceNowBulkResult = {
        accepted: 0,
        needs_choice: 0,
        failed: [],
      }
      for (const batch of batches(ordered, PER_CALL)) {
        const r = await api<ServiceNowBulkResult>(
          "/api/servicenow-changes/accept-selected/",
          {
            method: "POST",
            body: JSON.stringify({ ids: batch.map((c) => c.id) }),
          }
        )
        sum.accepted += r.accepted
        sum.needs_choice += r.needs_choice
        sum.failed.push(...r.failed)
      }
      return sum
    },
    onSuccess: (r) => {
      if (r.accepted) toast.success(`Accepted ${r.accepted}.`)
      if (r.needs_choice)
        toast.warning(
          `${plural(r.needs_choice, "record needs", "records need")} a choice.`,
          { action: show("Needs a choice") }
        )
      for (const f of r.failed.slice(0, 3))
        toast.error(`${f.name}: ${f.detail}`)
      if (r.failed.length > 3)
        toast.error(`${r.failed.length - 3} more could not be accepted.`, {
          action: show("Failed"),
        })
      if (!r.accepted && !r.needs_choice && !r.failed.length)
        toast.info("Nothing to accept.")
    },
    onError: (e) => apiErrorToast(e),
    onSettled: done,
  })
  const move = useMutation({
    mutationFn: async (rows: ServiceNowChange[]) => {
      for (const batch of batches(rows, PER_CALL))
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
  const rows = q.data?.results ?? []
  const {
    rail,
    columns: wiredColumns,
    filteredRows,
    restore,
  } = useTableFilters(columns, rows)
  // Only the rows in one state, from a message that counts them.
  const show = (state: string) => ({
    label: "Show",
    onClick: () => {
      setSelected([])
      restore({ what: [state] })
    },
  })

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
        {canChange && selected.length > 0 && (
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
                onClick={() => accept.mutate(selected)}
              >
                {accept.isPending ? "Accepting…" : "Accept"}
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
          title={ignored ? "Nothing ignored." : "Nothing to review."}
        />
      ) : (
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
            />
          </div>
        </div>
      )}
      {openId && (
        <ServiceNowChangeDialog
          id={openId}
          canChange={canChange}
          onClose={() => setOpenId(null)}
        />
      )}
    </div>
  )
}
