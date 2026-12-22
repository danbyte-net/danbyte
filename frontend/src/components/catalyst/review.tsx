import { useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { CatalystBulkResult, CatalystChange } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { batches } from "@/lib/bulk-batches"
import { buildCatalystChangeColumns } from "@/components/columns/catalyst-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { useTableFilters } from "@/components/table-filters"
import { Button } from "@/components/ui/button"
import { CatalystAcceptDialog } from "./accept-dialog"
import type { AcceptModules } from "./accept-dialog"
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
}: {
  id: string
  canChange: boolean
}) {
  const qc = useQueryClient()
  const [view, setView] = useState<"open" | "ignored">("open")
  const [selected, setSelected] = useState<CatalystChange[]>([])
  const [openId, setOpenId] = useState<string | null>(null)
  const [asking, setAsking] = useState<CatalystChange[] | null>(null)
  const [progress, setProgress] = useState<{ n: number; of: number } | null>(
    null
  )
  const stop = useRef(false)
  const stopped = () => stop.current
  const ignored = view === "ignored"
  const counts = useCatalystChangeCounts(id)
  const q = useQuery({
    queryKey: ["catalyst-changes", id, view],
    queryFn: () =>
      apiAll<CatalystChange>(
        `/api/catalyst-changes/?connection=${id}${ignored ? "&ignored=1" : ""}`
      ),
  })
  const columns = useMemo(
    () => buildCatalystChangeColumns({ selectable: canChange }),
    [canChange]
  )
  const done = () => {
    setSelected([])
    setProgress(null)
    refreshCatalyst(qc)
  }

  const accept = useMutation({
    mutationFn: async ({
      rows,
      modules,
    }: {
      rows: CatalystChange[]
      modules: AcceptModules
    }) => {
      // New sites first: the devices in later batches may wait for them.
      const ids = [...rows]
        .sort((a, b) => Number(b.kind === "site") - Number(a.kind === "site"))
        .map((c) => c.id)
      stop.current = false
      const sum = { accepted: 0, needs_choice: 0, stopped: false }
      const failed: CatalystBulkResult["failed"] = []
      let at = 0
      while (at < ids.length) {
        if (stopped()) {
          sum.stopped = true
          break
        }
        setProgress({ n: at, of: ids.length })
        const batch = ids.slice(at, at + PER_CALL)
        const r = await api<CatalystBulkResult>(
          "/api/catalyst-changes/accept-selected/",
          { method: "POST", body: JSON.stringify({ ids: batch, modules }) }
        )
        sum.accepted += r.accepted
        sum.needs_choice += r.needs_choice
        failed.push(...r.failed)
        at += batch.length
        // A slow batch hands back what it did not get to.
        if (r.left.length < batch.length) ids.push(...r.left)
      }
      return { ...sum, failed }
    },
    onSuccess: (r) => {
      if (r.accepted)
        toast.success(
          `Accepted ${r.accepted.toLocaleString()}.${r.stopped ? " Stopped." : ""}`
        )
      if (r.needs_choice)
        toast.warning(
          `${r.needs_choice} ${r.needs_choice === 1 ? "needs" : "need"} a choice.`,
          { action: show("Needs a choice") }
        )
      if (r.failed.length)
        toast.error(`${r.failed.length} could not be accepted.`, {
          description: `${r.failed[0].name}: ${r.failed[0].detail}`,
          action: show("Failed"),
        })
      if (!r.accepted && !r.needs_choice && !r.failed.length)
        toast.info("Nothing to accept.")
    },
    onError: (e) => apiErrorToast(e),
    onSettled: done,
  })
  const move = useMutation({
    mutationFn: async (rows: CatalystChange[]) => {
      for (const batch of batches(rows, PER_CALL))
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
        {canChange && (
          <div className="ml-auto flex items-center gap-2">
            {progress ? (
              <>
                <span className="num text-xs text-muted-foreground">
                  Accepting {progress.n.toLocaleString()} of{" "}
                  {progress.of.toLocaleString()}…
                </span>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => (stop.current = true)}
                >
                  Stop
                </Button>
              </>
            ) : selected.length > 0 ? (
              <>
                <span className="text-xs text-muted-foreground">
                  {selected.length.toLocaleString()} selected
                </span>
                <Button
                  writes="POST /api/catalyst-changes/{}-selected/"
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
                    writes="POST /api/catalyst-changes/module-models/"
                    size="sm"
                    disabled={busy}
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
                  writes="POST /api/catalyst-changes/module-models/"
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={() => setAsking(ready)}
                >
                  Accept {ready.length.toLocaleString()} ready
                </Button>
              )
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
              tableId="catalyst-changes"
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
        <CatalystChangeDialog
          id={openId}
          canChange={canChange}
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
            accept.mutate({ rows: asking, modules })
          }}
        />
      )}
    </div>
  )
}
