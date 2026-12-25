import { useEffect, useRef } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Download } from "lucide-react"

import {
  backgroundRun,
  backgroundRunAction,
  backgroundRunFile,
} from "@/lib/api"
import type { BackgroundRun, ImportResult } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

const LABEL: Record<BackgroundRun["state"], string> = {
  queued: "Waiting",
  running: "Running",
  done: "Done",
  cancelled: "Cancelled",
  failed: "Stopped",
}

const VARIANT = {
  queued: "secondary",
  running: "info",
  done: "success",
  cancelled: "secondary",
  failed: "destructive",
} as const

export function RunStateBadge({ run }: { run: Pick<BackgroundRun, "state"> }) {
  return <Badge variant={VARIANT[run.state]}>{LABEL[run.state]}</Badge>
}

export const isRunActive = (run: Pick<BackgroundRun, "state">) =>
  run.state === "queued" || run.state === "running"

/** What a run does, in a word. */
export const runKind = (run: BackgroundRun) =>
  run.dry_run ? "Check" : (KIND[run.kind] ?? "Import")

const KIND: Partial<Record<string, string>> = {
  accept: "Accept",
  findings: "Accept",
  export: "Export",
  edit: "Edit",
  delete: "Delete",
  merge: "Merge",
  review: "Review",
  renumber: "Renumber",
  tenant_delete: "Delete",
}

type Outcomes = BackgroundRun["counts"]

/** "4,950 created, 50 failed": the outcomes that happened. */
export function tally(counts: Outcomes, dryRun = false): string {
  const words: [string, string][] = [
    ["accepted", "accepted"],
    ["created", dryRun ? "new" : "created"],
    ["updated", dryRun ? "to update" : "updated"],
    ["deleted", "deleted"],
    ["exported", "rows"],
    ["merged", "merged"],
    ["renumbered", "renumbered"],
    ["skipped", "kept"],
    ["needs_choice", "need a choice"],
    ["failed", dryRun ? "with errors" : "failed"],
  ]
  return words
    .filter(([k]) => counts[k])
    .map(([k, word]) => `${counts[k]?.toLocaleString()} ${word}`)
    .join(", ")
}

/** "2,300 of 5,000", for as far as it got. */
export const progressText = (run: Pick<BackgroundRun, "done" | "total">) =>
  run.total === null
    ? run.done.toLocaleString()
    : `${run.done.toLocaleString()} of ${run.total.toLocaleString()}`

/** A run, polled while it is moving. Lists refresh once an import is through. */
export function useBackgroundRun(id: string) {
  const qc = useQueryClient()
  const query = useQuery({
    queryKey: ["background-run", id],
    queryFn: () => backgroundRun(id),
    enabled: !!id,
    refetchInterval: (q) =>
      q.state.data && isRunActive(q.state.data) ? 1000 : false,
  })
  const run = query.data
  const active = run ? isRunActive(run) : null
  const was = useRef(active)
  useEffect(() => {
    if (was.current && active === false) {
      if (run?.kind === "import" && !run.dry_run) void qc.invalidateQueries()
      else void qc.invalidateQueries({ queryKey: ["background-runs"] })
      void qc.invalidateQueries({ queryKey: ["app-notifications"] })
    }
    was.current = active
  }, [active, qc, run?.kind, run?.dry_run])
  return query
}

export function ProgressBar({
  run,
}: {
  run: Pick<BackgroundRun, "done" | "total">
}) {
  const pct = run.total ? Math.min(100, (run.done / run.total) * 100) : 0
  return (
    <div
      className="h-1.5 w-full overflow-hidden rounded-md bg-muted"
      role="progressbar"
      aria-label="Progress"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
    >
      <div
        className="h-full bg-primary transition-[width] duration-500"
        style={{ width: `${pct}%` }}
      />
    </div>
  )
}

/** Rows that were refused, and why. */
export function RowErrors({
  errors,
  total,
  whole = false,
}: {
  errors: (ImportResult["errors"][number] & { name?: string })[]
  /** All of them, when `errors` is only the first page. */
  total?: number
  /** As long as it is, on a page of its own, rather than scrolling inside. */
  whole?: boolean
}) {
  if (!errors.length) return null
  const more = (total ?? errors.length) - errors.length
  const named = errors.some((e) => e.name)
  return (
    <div className="grid gap-1.5">
      <div className={whole ? undefined : "max-h-72 overflow-auto"}>
        <SimpleTable
          columns={[
            // An object by its name, a row of a file by its number.
            {
              id: "row",
              header: named ? "Object" : "Row",
              cell: (e) =>
                named ? (
                  <span className="whitespace-nowrap">{e.name}</span>
                ) : (
                  <span className="num">{e.row.toLocaleString()}</span>
                ),
            },
            { id: "error", header: "Error", flex: true, cell: (e) => e.error },
          ]}
          data={errors}
          getRowKey={(e) => e.row}
        />
      </div>
      {more > 0 && (
        <p className="text-xs text-muted-foreground">
          {more.toLocaleString()} more in the{" "}
          {named ? "file" : "failed rows file"}
        </p>
      )}
    </div>
  )
}

/** One run as it goes and what came of it: the progress of the import dialog
 * and of a run's own page. */
export function RunPanel({
  id,
  whole,
  hint,
}: {
  id: string
  whole?: boolean
  /** Said under the bar while it runs. */
  hint?: string
}) {
  const qc = useQueryClient()
  const { data: run, error } = useBackgroundRun(id)
  const act = useMutation({
    mutationFn: (what: "cancel" | "continue") => backgroundRunAction(id, what),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["background-run", id] })
      void qc.invalidateQueries({ queryKey: ["background-runs"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  if (error) return <QueryError error={error} />
  if (!run) return <Loading />

  const active = isRunActive(run)
  // An accept leaves those that need a choice as well.
  const failed =
    (run.counts.failed ?? run.counts.skipped ?? 0) +
    (run.counts.needs_choice ?? 0)
  const left =
    run.kind === "import"
      ? "failed"
      : ["accept", "findings"].includes(run.kind)
        ? "not accepted"
        : "kept"
  const stopping = run.cancelling || (act.isPending && active)
  const said = tally(run.counts, run.dry_run || run.checking)
  return (
    <div className="grid min-w-0 grid-cols-1 gap-4">
      <div className="grid grid-cols-1 gap-2">
        <div className="flex min-h-8 items-center gap-3 text-sm">
          <RunStateBadge run={run} />
          <span className="min-w-0 flex-1 truncate">
            {run.state === "queued"
              ? run.waiting
              : active && run.total === null
                ? "Reading the file…"
                : active
                  ? [
                      run.checking
                        ? `Checking ${progressText(run)}`
                        : progressText(run),
                      failed && `${failed.toLocaleString()} ${left}`,
                    ]
                      .filter(Boolean)
                      .join(", ")
                  : run.state === "failed"
                    ? run.stopped_at || run.detail
                    : run.state === "cancelled"
                      ? run.done
                        ? `${progressText(run)} done${said ? `: ${said}` : ""}`
                        : "Nothing was changed"
                      : said || "Nothing done"}
          </span>
          {active ? (
            <Button
              variant="outline"
              size="sm"
              disabled={stopping}
              onClick={() => act.mutate("cancel")}
            >
              {stopping ? "Cancelling…" : "Cancel"}
            </Button>
          ) : (
            run.can_continue && (
              <Button
                variant="outline"
                size="sm"
                disabled={act.isPending}
                onClick={() => act.mutate("continue")}
              >
                {run.starts_over
                  ? act.isPending
                    ? "Starting…"
                    : "Start again"
                  : act.isPending
                    ? "Continuing…"
                    : "Continue"}
              </Button>
            )
          )}
          {run.can_download && (
            <Button asChild variant="outline" size="sm">
              <a href={backgroundRunFile(id, "download")} download>
                <Download /> Download
              </a>
            </Button>
          )}
          {run.can_download_failed && (
            <Button asChild variant="outline" size="sm">
              <a href={backgroundRunFile(id, "failed-rows")} download>
                <Download />{" "}
                {run.kind === "import"
                  ? "Failed rows"
                  : ["accept", "findings"].includes(run.kind)
                    ? "Not accepted"
                    : "Kept objects"}
              </a>
            </Button>
          )}
        </div>
        {active && <ProgressBar run={run} />}
        {active && hint && (
          <p className="text-xs text-muted-foreground">{hint}</p>
        )}
        {run.state === "failed" && run.stopped_at && (
          <p className="text-xs text-muted-foreground">
            {run.detail} {said && `${said} so far.`}
          </p>
        )}
      </div>
      <RowErrors errors={run.issues} total={failed} whole={whole} />
    </div>
  )
}
