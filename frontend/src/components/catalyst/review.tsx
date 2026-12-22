import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  CatalystAccepting,
  CatalystBulkResult,
  CatalystChange,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { batches } from "@/lib/bulk-batches"
import { isRunActive } from "@/components/background-run"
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
import {
  AcceptingButton,
  StopAccepting,
  sayAccepted,
  useAcceptingRows,
  useAcceptingStarted,
  useCatalystAccepting,
} from "./accepting"
import type { CatalystRest } from "./accepting"
import { CatalystChangeDialog } from "./change-dialog"
import { refreshCatalyst } from "./refresh"

/** MAX_BULK in integrations/catalyst_api.py. */
const PER_CALL = 50

type Failed = CatalystBulkResult["failed"]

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
  rest,
  onRestShown,
  onDetails,
}: {
  id: string
  canChange: boolean
  /** Show only what an accept left, as the bell's message links to. */
  rest?: CatalystRest
  onRestShown?: () => void
  /** Opens the details of the accept that is going on. */
  onDetails?: () => void
}) {
  const qc = useQueryClient()
  const [view, setView] = useState<"open" | "ignored">("open")
  const [selected, setSelected] = useState<CatalystChange[]>([])
  const [openId, setOpenId] = useState<string | null>(null)
  const [asking, setAsking] = useState<CatalystChange[] | null>(null)
  const run = useCatalystAccepting(id)
  const active = !!run && isRunActive(run)
  const { taken, pending } = useAcceptingRows(id, run)
  const started = useAcceptingStarted(id)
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
    () =>
      buildCatalystChangeColumns({
        selectable: canChange,
        accepting: new Set(pending),
      }),
    // Per step of the run, not per render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [canChange, pending.length, run?.id]
  )
  const done = () => {
    setSelected([])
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
      const sum = { accepted: 0, needs_choice: 0, failed: [] as Failed }
      let ids = rows.map((c) => c.id)
      while (ids.length) {
        const r = await api<CatalystBulkResult | { run: CatalystAccepting }>(
          "/api/catalyst-changes/accept-selected/",
          {
            method: "POST",
            body: JSON.stringify({ ids, modules, background: true }),
          }
        )
        // More than a few: the server goes on by itself.
        if ("run" in r) return r.run
        sum.accepted += r.accepted
        sum.needs_choice += r.needs_choice
        sum.failed.push(...r.failed)
        // A slow call hands back what it did not get to.
        ids = r.left.length < ids.length ? r.left : []
      }
      return sum
    },
    onSuccess: (r) => {
      if ("state" in r) started(r)
      else
        sayAccepted({ ...r, failed: r.failed.length }, show, {
          why:
            r.failed.length > 0
              ? `${r.failed[0].name}: ${r.failed[0].detail}`
              : undefined,
        })
    },
    onError: (e) => {
      apiErrorToast(e)
      // Somebody else was first: show theirs.
      void qc.invalidateQueries({ queryKey: ["catalyst-accepting", id] })
    },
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
  const waiting = new Set(pending)
  // Taken since the list was read, so on its way out of it.
  const rows = useMemo(() => {
    const gone = new Set(taken)
    return (q.data?.results ?? []).filter(
      (c) => !gone.has(c.id) || c.needs_choice || c.error
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q.data, taken.length])
  const {
    rail,
    columns: wiredColumns,
    filteredRows,
    restore,
  } = useTableFilters(columns, rows)
  // Only the rows in one state, from a message that counts them.
  const show = (what: CatalystRest) => {
    setView("open")
    setSelected([])
    restore({ what: [what === "failed" ? "Failed" : "Needs a choice"] })
  }
  useEffect(() => {
    if (!rest) return
    show(rest)
    onRestShown?.()
    // Once per link that names it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rest])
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
        {active ? (
          <div className="ml-auto flex items-center gap-2">
            <AcceptingButton run={run} onOpen={() => onDetails?.()} />
            <StopAccepting run={run} />
          </div>
        ) : (
          canChange && (
            <div className="ml-auto flex items-center gap-2">
              {accept.isPending ? (
                <Button size="sm" variant="outline" disabled>
                  Accepting…
                </Button>
              ) : selected.length > 0 ? (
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
              rowClassName={(r) =>
                waiting.has(r.id) ? "text-muted-foreground" : undefined
              }
            />
          </div>
        </div>
      )}
      {openId && (
        <CatalystChangeDialog
          id={openId}
          canChange={canChange && !waiting.has(openId)}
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
