import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { ioImport } from "@/lib/api"
import type { BackgroundRun, ImportOptions, ImportResult } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import {
  isRunActive,
  RowErrors,
  RunPanel,
  tally,
  useBackgroundRun,
} from "@/components/background-run"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"

/** What is to be imported: a chosen file, or text that was pasted. */
export type ImportSource = Parameters<typeof ioImport>[1]

/** Rows looked at right away; the rest on request or by the import itself. */
export const FIRST_CHECK = 200

export async function sourceOf(file: File): Promise<ImportSource> {
  const ext = file.name.split(".").pop()?.toLowerCase()
  if (ext === "xlsx") return { file }
  return {
    format: ext === "json" ? "json" : "csv",
    content: await file.text(),
    filename: file.name,
  }
}

/** "First 200 of 5,000 rows checked: 180 new, 18 to update, 2 with errors" */
export function checkedText(r: ImportResult): string {
  const left = r.not_processed ?? 0
  const seen = r.total - left
  const rows = left
    ? `First ${seen.toLocaleString()} of ${r.total.toLocaleString()} rows checked`
    : `${r.total.toLocaleString()} ${r.total === 1 ? "row" : "rows"} checked`
  return `${rows}: ${outcome(r) || "nothing to import"}`
}

const outcome = (r: ImportResult) =>
  tally(
    {
      created: r.created,
      updated: r.updated ?? 0,
      failed: r.errors.length,
    },
    r.dry_run
  )

/**
 * Checking and importing one file, for the import dialog and the Import page.
 * The first rows are checked as `check()` is called. A small file is imported
 * while the person waits; a large one becomes a background run they may leave.
 */
export function useImport(slug: string, onDone?: () => void) {
  const qc = useQueryClient()
  const [source, setSource] = useState<ImportSource | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)
  const [run, setRun] = useState<BackgroundRun | null>(null)

  const send = useMutation({
    mutationFn: ({ src, ...opts }: ImportOptions & { src: ImportSource }) =>
      ioImport(slug, src, opts),
    onSuccess: (r) => {
      if ("run" in r) {
        setResult(null)
        setRun(r.run)
        void qc.invalidateQueries({ queryKey: ["background-runs"] })
        return
      }
      setResult(r)
      if (r.dry_run) return
      void qc.invalidateQueries()
      if (!r.errors.length && !r.not_processed) {
        toast.success(`Imported: ${outcome(r)}`)
        reset()
        onDone?.()
      }
    },
    onError: (e) => apiErrorToast(e),
  })

  function reset() {
    setSource(null)
    setResult(null)
    setRun(null)
  }

  return {
    source,
    result,
    run,
    reset,
    busy: send.isPending ? send.variables : null,
    /** Look at the first rows, writing nothing. */
    check(src: ImportSource) {
      reset()
      setSource(src)
      send.mutate({ src, dry_run: true, limit: FIRST_CHECK })
    },
    checkAll() {
      if (source) send.mutate({ src: source, dry_run: true, background: true })
    },
    start(from?: number) {
      if (!source) return
      setRun(null)
      send.mutate({
        src: source,
        dry_run: false,
        background: true,
        start_row: from,
      })
    },
  }
}

type Import = ReturnType<typeof useImport>

/** What the check or the import said so far. */
export function ImportOutcome({
  job,
  hint,
}: {
  job: Import
  /** Said while a background run is going. */
  hint?: string
}) {
  const { result, run, busy } = job
  if (run) return <RunPanel id={run.id} hint={hint} />
  if (busy && !result)
    return (
      <p className="text-sm text-muted-foreground" role="status">
        {busy.dry_run ? "Checking rows…" : "Importing…"}
      </p>
    )
  if (!result) return null
  const left = result.not_processed ?? 0
  return (
    <div className="grid gap-3">
      <p className="text-sm" role="status">
        {result.dry_run
          ? checkedText(result)
          : `Imported: ${outcome(result) || "nothing"}`}
        {!result.dry_run && left > 0 && (
          <span className="text-muted-foreground">
            {`. ${left.toLocaleString()} rows left, from row ${result.continue_from?.toLocaleString()}.`}
          </span>
        )}
      </p>
      <RowErrors errors={result.errors} />
    </div>
  )
}

/** The buttons that belong to {@link ImportOutcome}. */
export function ImportActions({ job }: { job: Import }) {
  const { result, run, busy, source } = job
  if (run)
    return run.dry_run ? <ImportAfterCheck job={job} id={run.id} /> : null
  const left = result?.not_processed ?? 0
  const done = !!result && !result.dry_run
  if (done && !left) return null
  return (
    <>
      {!done && left > 0 && (
        <OutsideSet what="Imports">
          {(blocked) => (
            <Button
              variant="outline"
              size="sm"
              disabled={!!busy || blocked}
              onClick={job.checkAll}
            >
              Check all rows
            </Button>
          )}
        </OutsideSet>
      )}
      <OutsideSet what="Imports">
        {(blocked) => (
          <Button
            size="sm"
            disabled={!source || !!busy || blocked}
            onClick={() =>
              job.start(done ? (result.continue_from ?? undefined) : undefined)
            }
          >
            {busy && !busy.dry_run
              ? "Importing…"
              : done
                ? "Continue"
                : "Import"}
          </Button>
        )}
      </OutsideSet>
    </>
  )
}

function ImportAfterCheck({ job, id }: { job: Import; id: string }) {
  const { data } = useBackgroundRun(id)
  return (
    <OutsideSet what="Imports">
      {(blocked) => (
        <Button
          size="sm"
          disabled={!!job.busy || !data || isRunActive(data) || blocked}
          onClick={() => job.start()}
        >
          {job.busy ? "Importing…" : "Import"}
        </Button>
      )}
    </OutsideSet>
  )
}
