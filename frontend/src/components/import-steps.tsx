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
import { FormCheckbox } from "@/components/forms/checkbox"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"

/** What is to be imported: a chosen file, or text that was pasted. */
export type ImportSource = Parameters<typeof ioImport>[1]

/** Rows looked at right away; the rest on request or by the import itself. */
export const FIRST_CHECK = 200

/** "First 200 of 5,000 rows checked: 180 new, 18 to update, 2 with errors" */
export function checkedText(r: ImportResult): string {
  const seen = (r.continue_from ?? (r.total ?? 0) + 1) - 1
  const n = seen.toLocaleString()
  // A very large sheet is not read to its end for a first look.
  const rows = !r.continue_from
    ? `${n} ${seen === 1 ? "row" : "rows"} checked`
    : r.total === null
      ? `First ${n} rows checked`
      : `First ${n} of ${r.total.toLocaleString()} rows checked`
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
  const [strict, setStrict] = useState(false)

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
      if (r.dry_run || r.imported === false) return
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
    strict,
    setStrict,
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
        only_if_valid: strict || undefined,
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
          : result.imported === false
            ? "Nothing was imported: fix these rows and choose the file again."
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
  const left = !!result?.continue_from
  const done = !!result && !result.dry_run
  if (done && !left) return null
  // A bad row already seen: this import would only come back with it.
  const refused = job.strict && !done && !!result?.errors.length
  return (
    <>
      {!done && (
        <FormCheckbox
          label="Only if every row is fine"
          info="All rows are checked first, and nothing is imported when one has an error. If something changes in between, a row can still fail and the others stay imported."
          checked={job.strict}
          onChange={job.setStrict}
          className="order-first mr-auto items-center"
        />
      )}
      {!done && left && (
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
            disabled={!source || !!busy || refused || blocked}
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
  const refused = job.strict && !!data?.counts.failed
  return (
    <OutsideSet what="Imports">
      {(blocked) => (
        <Button
          size="sm"
          disabled={
            !!job.busy || !data || isRunActive(data) || refused || blocked
          }
          onClick={() => job.start()}
        >
          {job.busy ? "Importing…" : "Import"}
        </Button>
      )}
    </OutsideSet>
  )
}
