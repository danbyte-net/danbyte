import { useEffect, useRef } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api, backgroundRunAction } from "@/lib/api"
import type { CatalystAccepting } from "@/lib/api"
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
import { refreshCatalyst } from "./refresh"

/** The rest of an accept, as the review list can be filtered to it. */
export type CatalystRest = "choice" | "failed"

const acceptingKey = (id: string) => ["catalyst-accepting", id]

/** The accept going on for a connection, whoever started it, else the last
 * one. Looked at every other second while it goes, and now and then to notice
 * one a colleague starts. */
export function useCatalystAccepting(id: string, enabled = true) {
  const q = useQuery({
    queryKey: acceptingKey(id),
    queryFn: () =>
      api<{ run: CatalystAccepting | null }>(
        `/api/catalyst-connections/${id}/accepting/`
      ),
    enabled,
    refetchInterval: (query) =>
      query.state.data?.run && isRunActive(query.state.data.run)
        ? 1500
        : 20_000,
  })
  return q.data?.run ?? null
}

/** The changes a running accept took already and those it has to come to. */
export function useAcceptingRows(id: string, run: CatalystAccepting | null) {
  const active = !!run && isRunActive(run)
  const q = useQuery({
    queryKey: [...acceptingKey(id), "ids", run?.id],
    queryFn: () =>
      api<{ ids: string[] }>(
        `/api/catalyst-connections/${id}/accepting/?ids=1`
      ).then((r) => r.ids),
    enabled: active,
    staleTime: Infinity,
  })
  const ids = active ? (q.data ?? []) : []
  // The list held what was left at the time it was read.
  const from = run ? Math.max(0, run.done - (run.total - ids.length)) : 0
  return { taken: ids.slice(0, from), pending: ids.slice(from) }
}

/** After an accept was started: show it at once. */
export function useAcceptingStarted(id: string) {
  const qc = useQueryClient()
  return (run: CatalystAccepting) => qc.setQueryData(acceptingKey(id), { run })
}

/** What was taken, and a way to each part of what was not. */
export function sayAccepted(
  r: { accepted: number; needs_choice: number; failed: number },
  show: (rest: CatalystRest) => void,
  how: { stopped?: boolean; why?: string } = {}
) {
  const action = (rest: CatalystRest) => ({
    label: "Show",
    onClick: () => show(rest),
  })
  if (r.accepted)
    toast.success(
      `Accepted ${r.accepted.toLocaleString()}.${how.stopped ? " Stopped." : ""}`
    )
  if (r.needs_choice)
    toast.warning(
      `${r.needs_choice.toLocaleString()} ${r.needs_choice === 1 ? "needs" : "need"} a choice.`,
      { action: action("choice") }
    )
  if (r.failed)
    toast.error(`${r.failed.toLocaleString()} could not be accepted.`, {
      description: how.why,
      action: action("failed"),
    })
  if (!r.accepted && !r.needs_choice && !r.failed)
    toast.info(how.stopped ? "Stopped." : "Nothing to accept.")
}

/** Keeps the page in step with an accept that goes on by itself: the numbers
 * on the tabs with every look, the lists every few seconds, and a word at the
 * end. */
export function useAcceptingWatch(
  id: string,
  run: CatalystAccepting | null,
  show: (rest: CatalystRest) => void
) {
  const qc = useQueryClient()
  const active = !!run && isRunActive(run)
  const seen = useRef<string | null>(null)
  const read = useRef(0)
  const done = run?.done
  useEffect(() => {
    if (!run) return
    if (active) {
      seen.current = run.id
      if (Date.now() - read.current > 5000) {
        read.current = Date.now()
        refreshCatalyst(qc)
      } else {
        for (const key of ["catalyst-changes", "catalyst-links"])
          void qc.invalidateQueries({ queryKey: [key, id, "counts"] })
      }
      return
    }
    if (seen.current !== run.id) return
    seen.current = null
    refreshCatalyst(qc)
    void qc.invalidateQueries({ queryKey: ["app-notifications"] })
    if (run.state === "failed") toast.error(run.detail)
    sayAccepted(
      {
        accepted: run.counts.accepted ?? 0,
        needs_choice: run.counts.needs_choice ?? 0,
        failed: run.counts.failed ?? 0,
      },
      show,
      { stopped: run.state !== "done" }
    )
    // Per step of the run: `show` is a new function on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.id, active, done])
}

const acceptingText = (run: CatalystAccepting) =>
  run.cancelling
    ? "Stopping…"
    : run.waiting || `Accepting ${progressText(run)}…`

/** "Accepting 312 of 796…" where the Accept button was: opens the details. */
export function AcceptingButton({
  run,
  size = "sm",
  onOpen,
}: {
  run: CatalystAccepting
  size?: "sm" | "xs"
  onOpen: () => void
}) {
  return (
    <Button size={size} variant="outline" className="num" onClick={onOpen}>
      {acceptingText(run)}
    </Button>
  )
}

export function StopAccepting({ run }: { run: CatalystAccepting }) {
  const qc = useQueryClient()
  const stop = useMutation({
    mutationFn: () => backgroundRunAction(run.id, "cancel"),
    onError: (e) => apiErrorToast(e),
    onSettled: () =>
      void qc.invalidateQueries({ queryKey: ["catalyst-accepting"] }),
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
export function AcceptingDialog({
  run,
  onClose,
  onShow,
}: {
  run: CatalystAccepting
  onClose: () => void
  onShow: (rest: CatalystRest) => void
}) {
  const active = isRunActive(run)
  const rest = (what: CatalystRest, n: number | undefined) =>
    n ? (
      <span className="flex items-center gap-3">
        <span className="num">{n.toLocaleString()}</span>
        <button
          type="button"
          className="link text-xs"
          onClick={() => {
            onClose()
            onShow(what)
          }}
        >
          Show
        </button>
      </span>
    ) : (
      dash
    )
  const rows: KvRow[] = [
    {
      label: "Accepted",
      value: (
        <span className="num">
          {(run.counts.accepted ?? 0).toLocaleString()}
        </span>
      ),
    },
    { label: "Need a choice", value: rest("choice", run.counts.needs_choice) },
    { label: "Failed", value: rest("failed", run.counts.failed) },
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
          {active && <StopAccepting run={run} />}
          <Button size="sm" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
