import { useEffect, useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate, useSearch } from "@tanstack/react-router"
import { X } from "lucide-react"
import { toast } from "sonner"

import { api, backgroundRunAction } from "@/lib/api"
import type { ImportAccepting, ImportBulkResult } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import {
  ProgressBar,
  RunStateBadge,
  isRunActive,
  progressText,
} from "@/components/background-run"
import { TimeCell } from "@/components/cells/time-ago"
import { KvTable, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

// Accepting many proposals of an import (Catalyst Center, ServiceNow). The
// server goes on by itself (integrations/accept_runs.py); this shows it.

/** The import: the start of its API paths and query keys. */
export type ImportSource = "catalyst" | "servicenow"

const runKey = (source: ImportSource, id: string) => [`${source}-accepting`, id]
const runPath = (source: ImportSource, id: string) =>
  `/api/${source}-connections/${id}/accepting/`

/** After a change to the review list, the links or the connection. */
function useRefresh(source: ImportSource) {
  const qc = useQueryClient()
  return () => {
    for (const key of ["changes", "change", "links", "connection"])
      void qc.invalidateQueries({ queryKey: [`${source}-${key}`] })
  }
}

/** The accept going on for a connection, whoever started it, else the last
 * one. Looked at every other second while it goes, and now and then to notice
 * one a colleague starts. */
function useAccepting(source: ImportSource, id: string, enabled = true) {
  const q = useQuery({
    queryKey: runKey(source, id),
    queryFn: () => api<{ run: ImportAccepting | null }>(runPath(source, id)),
    enabled,
    refetchInterval: (query) =>
      query.state.data?.run && isRunActive(query.state.data.run)
        ? 1500
        : 20_000,
  })
  return q.data?.run ?? null
}

/** What was taken, and a way to what was not. */
function sayAccepted(
  r: { accepted: number; needs_choice: number; failed: number },
  show: () => void,
  how: { stopped?: boolean; why?: string } = {}
) {
  const n = (count: number) => count.toLocaleString()
  const said = [
    r.accepted > 0 && `Accepted ${n(r.accepted)}.`,
    r.needs_choice > 0 &&
      `${n(r.needs_choice)} ${r.needs_choice === 1 ? "needs" : "need"} a choice.`,
    r.failed > 0 && `${n(r.failed)} could not be accepted.`,
    how.stopped && "Stopped.",
  ]
    .filter(Boolean)
    .join(" ")
  if (r.needs_choice || r.failed)
    toast.warning(said, {
      description: how.why,
      action: { label: "Show", onClick: show },
    })
  else if (r.accepted) toast.success(said)
  else toast.info(said || "Nothing to accept.")
}

/** For the page of a connection: keeps it in step with an accept that goes on
 * by itself, and gives the parts that show it. */
export function useConnectionAccepting(
  source: ImportSource,
  id: string,
  { enabled, onReview }: { enabled: boolean; onReview: boolean }
) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const search: Record<string, unknown> = useSearch({ strict: false })
  const run = useAccepting(source, id, enabled)
  const refresh = useRefresh(source)
  const [details, setDetails] = useState(false)
  const active = !!run && isRunActive(run)
  const left = typeof search.left === "string" ? search.left : undefined
  // Only what a run left, or everything again.
  const showLeft = (runId: string | undefined) =>
    void nav({
      to: ".",
      search: (prev: Record<string, unknown>) => ({
        ...prev,
        ...(runId && { tab: "review" }),
        left: runId,
      }),
      replace: !runId,
    })

  const seen = useRef<string | null>(null)
  const read = useRef(0)
  useEffect(() => {
    if (!run) return
    if (active) {
      seen.current = run.id
      // The numbers on the tabs with every look, the lists now and then.
      if (Date.now() - read.current > 5000) {
        read.current = Date.now()
        refresh()
      } else {
        for (const key of ["changes", "links"])
          void qc.invalidateQueries({
            queryKey: [`${source}-${key}`, id, "counts"],
          })
      }
      return
    }
    if (seen.current !== run.id) return
    seen.current = null
    refresh()
    void qc.invalidateQueries({ queryKey: [...runKey(source, id), "left"] })
    void qc.invalidateQueries({ queryKey: ["app-notifications"] })
    if (run.state === "failed") toast.error(run.detail)
    sayAccepted(
      {
        accepted: run.counts.accepted ?? 0,
        needs_choice: run.counts.needs_choice ?? 0,
        failed: run.counts.failed ?? 0,
      },
      () => showLeft(run.id),
      { stopped: run.state !== "done" }
    )
    // Per step of the run: the functions are new on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.id, active, run?.done])

  return {
    /** For the review list. */
    review: {
      left,
      onLeft: showLeft,
      onDetails: () => setDetails(true),
    } satisfies ReviewAccepting,
    /** Beside the title, on the tabs that don't show it themselves. */
    badge: active && !onReview && (
      <AcceptingButton run={run} size="xs" onOpen={() => setDetails(true)} />
    ),
    dialog: details && run && (
      <AcceptingDialog
        source={source}
        run={run}
        onClose={() => setDetails(false)}
        onShow={() => showLeft(run.id)}
      />
    ),
  }
}

export interface ReviewAccepting {
  /** The run of which only what it left is shown. */
  left?: string
  onLeft?: (runId: string | undefined) => void
  /** Opens the details of the accept that is going on. */
  onDetails?: () => void
}

interface Reviewed {
  id: string
  needs_choice: boolean
  error: string
}

/** For a review list: accepting, what a running accept does to the rows, and
 * showing only what one left. */
export function useReviewAccept<T extends Reviewed>(
  source: ImportSource,
  id: string,
  listed: readonly T[] | undefined,
  { left, onLeft, onDetails }: ReviewAccepting
) {
  const qc = useQueryClient()
  const run = useAccepting(source, id)
  const active = !!run && isRunActive(run)
  // The ids of an accept so small that it needed no run.
  const [small, setSmall] = useState<string[] | null>(null)

  const going = useQuery({
    queryKey: [...runKey(source, id), "ids", run?.id],
    queryFn: () =>
      api<{ ids: string[] }>(`${runPath(source, id)}?ids=1`).then((r) => r.ids),
    enabled: active,
    staleTime: Infinity,
  })
  const ids = active ? (going.data ?? []) : []
  // The list held what was left at the time it was read.
  const from = run ? Math.max(0, run.done - (run.total - ids.length)) : 0

  const rest = useQuery({
    queryKey: [...runKey(source, id), "left", left],
    queryFn: () =>
      api<{ left: string[] }>(
        `${runPath(source, id)}?left=${encodeURIComponent(left ?? "")}`
      ).then((r) => r.left),
    enabled: !!left,
  })
  const only = small ?? (left ? rest.data : undefined)

  const rows = useMemo(() => {
    // Taken since the list was read, so on its way out of it.
    const taken = new Set(ids.slice(0, from))
    const wanted = only && new Set(only)
    return (listed ?? []).filter(
      (c) =>
        (!taken.has(c.id) || c.needs_choice || c.error) &&
        (!wanted || wanted.has(c.id))
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listed, going.data, from, active, only])
  const pending = useMemo(
    () => new Set(ids.slice(from)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [going.data, from, active]
  )

  const refresh = useRefresh(source)
  const accept = useMutation({
    mutationFn: async ({
      ids: asked,
      body,
    }: {
      ids: string[]
      /** What else goes with them. */
      body?: Record<string, unknown>
    }) => {
      const sum: ImportBulkResult = { accepted: 0, needs_choice: 0, failed: [] }
      let now = asked
      while (now.length) {
        const r = await api<ImportBulkResult | { run: ImportAccepting }>(
          `/api/${source}-changes/accept-selected/`,
          {
            method: "POST",
            body: JSON.stringify({ ...body, ids: now, background: true }),
          }
        )
        // More than a few: the server goes on by itself.
        if ("run" in r) return r.run
        sum.accepted += r.accepted
        sum.needs_choice += r.needs_choice
        sum.failed.push(...r.failed)
        // A slow call hands back what it did not get to.
        const again = r.left ?? []
        now = again.length < now.length ? again : []
      }
      return sum
    },
    onSuccess: (r, { ids: asked }) => {
      if ("state" in r) {
        qc.setQueryData(runKey(source, id), { run: r })
        return
      }
      const first = r.failed.at(0)
      sayAccepted(
        { ...r, failed: r.failed.length },
        // Those accepted are gone from the list.
        () => setSmall(asked),
        { why: first && `${first.name}: ${first.detail}` }
      )
    },
    onError: (e) => {
      apiErrorToast(e)
      // Somebody else was first: show theirs.
      void qc.invalidateQueries({ queryKey: runKey(source, id) })
    },
    onSettled: refresh,
  })

  const all = () => {
    setSmall(null)
    if (left) onLeft?.(undefined)
  }
  return {
    accept,
    rows,
    pending,
    /** Changes when other rows are asked for: the filters start over. */
    only: small ? small.join() : (left ?? ""),
    onlyChip: only && (
      <Button size="xs" variant="outline" onClick={all}>
        Not accepted
        <X aria-label="Show all" />
      </Button>
    ),
    /** In the place of the Accept button while an accept goes on. */
    progress: (active ? (
      <>
        <AcceptingButton run={run} onOpen={() => onDetails?.()} />
        <StopAccepting source={source} run={run} />
      </>
    ) : accept.isPending ? (
      <Button size="sm" variant="outline" disabled>
        Accepting…
      </Button>
    ) : null) as ReactNode,
  }
}

const acceptingText = (run: ImportAccepting) =>
  run.cancelling
    ? "Stopping…"
    : run.waiting || `Accepting ${progressText(run)}…`

/** "Accepting 312 of 796…": opens the details. */
function AcceptingButton({
  run,
  size = "sm",
  onOpen,
}: {
  run: ImportAccepting
  size?: "sm" | "xs"
  onOpen: () => void
}) {
  return (
    <Button size={size} variant="outline" className="num" onClick={onOpen}>
      {acceptingText(run)}
    </Button>
  )
}

function StopAccepting({
  run,
  source,
}: {
  run: ImportAccepting
  source: ImportSource
}) {
  const qc = useQueryClient()
  const stop = useMutation({
    mutationFn: () => backgroundRunAction(run.id, "cancel"),
    onError: (e) => apiErrorToast(e),
    onSettled: () =>
      void qc.invalidateQueries({ queryKey: [`${source}-accepting`] }),
  })
  if (!run.may_stop) return null
  const stopping = stop.isPending || run.cancelling
  return (
    <Button
      size="sm"
      variant="outline"
      disabled={stopping}
      onClick={() => stop.mutate()}
    >
      {stopping ? "Stopping…" : "Stop"}
    </Button>
  )
}

/** How far an accept is and what came of it so far. */
function AcceptingDialog({
  source,
  run,
  onClose,
  onShow,
}: {
  source: ImportSource
  run: ImportAccepting
  onClose: () => void
  onShow: () => void
}) {
  const active = isRunActive(run)
  const count = (n: number | undefined) =>
    n ? <span className="num">{n.toLocaleString()}</span> : dash
  const rows: KvRow[] = [
    { label: "Accepted", value: count(run.counts.accepted) },
    { label: "Need a choice", value: count(run.counts.needs_choice) },
    { label: "Failed", value: count(run.counts.failed) },
    { label: "Started by", value: run.started_by || dash },
    { label: "Started", value: <TimeCell iso={run.created_at} /> },
  ]
  if (run.finished_at && !active)
    rows.push({ label: "Finished", value: <TimeCell iso={run.finished_at} /> })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Accepting changes</DialogTitle>
          <DialogDescription>
            {active
              ? "Goes on when you close this or leave the page."
              : run.detail || "What was accepted stays."}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-2">
            <div className="flex items-center gap-3 text-sm">
              <RunStateBadge run={run} />
              <span className="num">{progressText(run)}</span>
              {run.waiting && (
                <span className="text-xs text-muted-foreground">
                  {run.waiting}
                </span>
              )}
            </div>
            <ProgressBar run={run} />
          </div>
          <KvTable rows={rows} />
        </div>
        <DialogFooter>
          {!active && !!(run.counts.failed || run.counts.needs_choice) && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                onClose()
                onShow()
              }}
            >
              Show not accepted
            </Button>
          )}
          {active && <StopAccepting source={source} run={run} />}
          <Button size="sm" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
