import { useEffect, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Trash2, X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { PrtgDeleteResult } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import {
  BatchFailure,
  IDS_PER_CALL,
  askInBatches,
  batchCount,
  batchStoppedToast,
  runBatches,
  sumCounts,
  sumOf,
} from "@/lib/bulk-batches"
import type { BatchProgress } from "@/lib/bulk-batches"
import { bulkWrite } from "@/lib/bulk-write"
import { useWorkingSet } from "@/lib/change-set"
import { Button } from "@/components/ui/button"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { FormCheckbox } from "@/components/forms"
import { Loading } from "@/components/loading"
import { PendingLabel } from "@/components/pending-label"
import { prtgDeleteToast } from "@/components/prtg/delete-toast"

/** What a `bulk-delete` endpoint built on the backend's SafeBulkDeleteMixin
 * answers - for a dry run as for the real thing. */
export interface SafeBulkDeleteResult {
  deleted: number
  deleted_ids: string[]
  skipped: { id: string; name: string; reason: string }[]
  impact: { label: string; count: number }[]
  /** What the rows let go of but keep, such as a stack's member devices. */
  released?: { label: string; count: number }[]
  /** Rows that go but are worth naming first, grouped by `label` - a power
   * feed still cabled to a device. */
  notes?: SafeBulkDeleteNote[]
  dry_run: boolean
  /** Devices and VMs, on a dry run the caller may write PRTG for: what the
   * rows have in PRTG. */
  prtg?: PrtgDeleteSummary
  /** Devices and VMs: what the delete did in PRTG. */
  prtg_results?: PrtgDeleteResult[]
}

export interface PrtgDeleteSummary {
  linked: number
  created: number
  other: number
  default_remove: boolean
}

export interface SafeBulkDeleteNote {
  id: string
  name: string
  label: string
  detail: string
}

/** A choice the delete can take, sent as `{[key]: true}` with the dry run
 * and the delete - a power panel's "delete its feeds too". Offered once the
 * preview keeps a row. */
export interface SafeBulkDeleteOption {
  key: string
  label: string
}

export interface SafeBulkDeleteBarProps<T extends { id: string }> {
  selected: T[]
  /** The list endpoint, e.g. "/api/circuits/"; `bulk-delete/` is appended. */
  endpoint: string
  /** ["circuit", "circuits"] */
  noun: [string, string]
  /** Query key prefixes to refresh after a delete. */
  invalidate: string[][]
  onCleared: () => void
  /** More of the bar's actions, before Delete - an Edit link. */
  actions?: React.ReactNode
  /** Offer Delete (default true). */
  canDelete?: boolean
  option?: SafeBulkDeleteOption
  /** Offer "Also remove from PRTG" when the rows are linked there
   * (devices and VMs). */
  prtg?: boolean
}

const plural = (n: number, [one, many]: [string, string]) =>
  `${n} ${n === 1 ? one : many}`

/** Several answers as one, for a selection sent in batches: the rows and
 * what goes with them added up, and every batch's kept rows. */
export function mergeDeleteAnswers(
  answers: SafeBulkDeleteResult[]
): SafeBulkDeleteResult {
  return {
    deleted: sumOf(answers, (a) => a.deleted),
    deleted_ids: answers.flatMap((a) => a.deleted_ids),
    skipped: answers.flatMap((a) => a.skipped),
    impact: sumCounts(answers.map((a) => a.impact)),
    released: sumCounts(answers.map((a) => a.released ?? [])),
    notes: answers.flatMap((a) => a.notes ?? []),
    dry_run: answers.every((a) => a.dry_run),
    ...(answers.some((a) => a.prtg)
      ? {
          prtg: {
            linked: sumOf(answers, (a) => a.prtg?.linked ?? 0),
            created: sumOf(answers, (a) => a.prtg?.created ?? 0),
            other: sumOf(answers, (a) => a.prtg?.other ?? 0),
            default_remove: answers.some((a) => a.prtg?.default_remove),
          },
        }
      : {}),
    ...(answers.some((a) => a.prtg_results)
      ? { prtg_results: answers.flatMap((a) => a.prtg_results ?? []) }
      : {}),
  }
}

/** Notes under their label, labels in the order they first come. */
export function groupNotes(
  notes: SafeBulkDeleteNote[]
): [string, SafeBulkDeleteNote[]][] {
  const out = new Map<string, SafeBulkDeleteNote[]>()
  for (const n of notes) out.set(n.label, [...(out.get(n.label) ?? []), n])
  return [...out]
}

/**
 * The selection bar for lists whose rows may be in use. Delete first asks the
 * server what would happen (a dry run): which rows go, what goes with them,
 * and which are skipped because something still uses them - then deletes
 * only the free ones. Nothing is removed halfway without the user seeing it.
 * More rows than one call takes go in batches, the dry run and the delete
 * alike (#286); a batch that fails stops the delete, and the toast says how
 * far it got.
 */
export function SafeBulkDeleteBar<T extends { id: string }>({
  selected,
  endpoint,
  noun,
  invalidate,
  onCleared,
  actions,
  canDelete = true,
  option,
  prtg,
}: SafeBulkDeleteBarProps<T>) {
  const [open, setOpen] = useState(false)
  if (selected.length === 0) return null
  return (
    <>
      <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center">
        <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
          <span className="pl-2 text-xs font-medium text-foreground">
            {selected.length} selected
          </span>
          <span className="h-4 w-px bg-border" />
          {actions}
          {canDelete && (
            <Button
              writes={`POST ${endpoint}bulk-delete/`}
              size="sm"
              variant="ghost"
              className="h-7 px-2 text-destructive hover:text-destructive"
              onClick={() => setOpen(true)}
            >
              <Trash2 className="mr-1 h-3 w-3" /> Delete
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            className="h-7 w-7 p-0"
            onClick={onCleared}
            aria-label="Clear selection"
          >
            <X className="h-3 w-3" />
          </Button>
        </div>
      </div>
      {open && (
        <SafeBulkDeleteDialog
          ids={selected.map((r) => r.id)}
          endpoint={endpoint}
          noun={noun}
          invalidate={invalidate}
          option={option}
          prtg={prtg}
          onClose={() => setOpen(false)}
          onDone={onCleared}
        />
      )}
    </>
  )
}

/** The confirmation itself, for a bar of its own that offers Delete
 * beside other actions. */
export function SafeBulkDeleteDialog({
  ids,
  endpoint,
  noun,
  invalidate,
  option,
  prtg,
  onClose,
  onDone,
}: {
  ids: string[]
  endpoint: string
  noun: [string, string]
  invalidate: string[][]
  option?: SafeBulkDeleteOption
  prtg?: boolean
  onClose: () => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  const url = `${endpoint}bulk-delete/`
  // In a change set only the rows themselves go: PRTG is changed at once.
  const collecting = !!useWorkingSet()
  const [progress, setProgress] = useState<BatchProgress | null>(null)
  // The option is offered once a preview keeps a row, and stays offered.
  const [offered, setOffered] = useState(false)
  const [optionOn, setOptionOn] = useState(false)
  // Null until the first preview says what the rows have in PRTG.
  const [prtgOn, setPrtgOn] = useState<boolean | null>(null)
  const send = (part: string[], dryRun: boolean, on: boolean) =>
    api<SafeBulkDeleteResult>(url, {
      method: "POST",
      body: JSON.stringify({
        ids: part,
        ...(dryRun ? { dry_run: true } : {}),
        ...(option && on ? { [option.key]: true } : {}),
        ...(prtg && !dryRun && prtgOn ? { prtg: "remove" } : {}),
      }),
    })
  const preview = useMutation({
    mutationFn: async (on: boolean) =>
      mergeDeleteAnswers(
        await askInBatches(ids, IDS_PER_CALL, (part) => send(part, true, on))
      ),
    onSuccess: (res) => {
      if (res.skipped.length > 0) setOffered(true)
      if (prtgOn === null && res.prtg?.linked)
        setPrtgOn(res.prtg.default_remove)
    },
    onError: (err) => {
      apiErrorToast(err)
      onClose()
    },
  })
  const run = useMutation({
    mutationFn: async () =>
      mergeDeleteAnswers(
        // What PRTG answers per device comes back from plain calls only.
        prtg && prtgOn
          ? await runBatches(
              ids,
              IDS_PER_CALL,
              (part) => send(part, false, optionOn),
              setProgress
            )
          : await bulkWrite<SafeBulkDeleteResult>(
              url,
              ids,
              option && optionOn ? { [option.key]: true } : {},
              setProgress
            )
      ),
    onSuccess: (res) => {
      const skipped = res.skipped.length
      toast.success(
        `Deleted ${plural(res.deleted, noun)}.` +
          (skipped ? ` ${skipped} still in use, kept.` : "")
      )
      prtgDeleteToast(res.prtg_results)
      onClose()
      onDone()
    },
    onError: (err) => {
      if (!(err instanceof BatchFailure)) {
        apiErrorToast(err)
        return
      }
      // Some batches went through: say how many rows went, and close. The
      // rest stay selected for another go.
      const went: SafeBulkDeleteResult[] = err.results
      batchStoppedToast(
        `Deleted ${sumOf(went, (r) => r.deleted)} of ${plural(ids.length, noun)}.`,
        err
      )
      onClose()
    },
    onSettled: () => {
      for (const key of invalidate) qc.invalidateQueries({ queryKey: key })
    },
  })
  const { mutate: ask } = preview
  useEffect(() => {
    ask(optionOn)
  }, [ask, optionOn])

  const p = preview.data
  const free = p?.deleted ?? 0
  return (
    <AlertDialog open onOpenChange={(o) => !o && !run.isPending && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            Delete {plural(ids.length, noun)}?
          </AlertDialogTitle>
          <AlertDialogDescription>
            {collecting
              ? "It is added to the change set. Nothing is deleted before the merge."
              : "This can't be undone."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {!p ? (
          <Loading className="min-h-16" />
        ) : (
          <div className="space-y-3 text-xs">
            <p className="text-foreground">
              {free
                ? `${plural(free, noun)} will be deleted.`
                : "Nothing can be deleted."}
            </p>
            {p.impact.length > 0 && (
              <div>
                <p className="mb-1 text-muted-foreground">Removed with them</p>
                <ul className="rounded-md bg-muted/40 px-3 py-2 text-foreground">
                  {p.impact.map((i) => (
                    <li key={i.label}>
                      {i.count} {i.label}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {!!p.released?.length && (
              <div>
                <p className="mb-1 text-muted-foreground">Released, kept</p>
                <ul className="rounded-md bg-muted/40 px-3 py-2 text-foreground">
                  {p.released.map((i) => (
                    <li key={i.label}>
                      {i.count} {i.label}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {p.skipped.length > 0 && (
              <div>
                <p className="mb-1 text-muted-foreground">Kept, still in use</p>
                <ul className="max-h-40 overflow-y-auto rounded-md bg-muted/40 px-3 py-2 text-foreground">
                  {p.skipped.map((s) => (
                    <li key={s.id}>
                      <span className="font-medium">{s.name}</span>{" "}
                      <span className="text-muted-foreground">{s.reason}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {groupNotes(p.notes ?? []).map(([label, notes]) => (
              <div key={label}>
                <p className="mb-1 text-muted-foreground">{label}</p>
                <ul className="max-h-40 overflow-y-auto rounded-md bg-muted/40 px-3 py-2 text-foreground">
                  {notes.map((n) => (
                    <li key={n.id}>
                      <span className="font-medium">{n.name}</span>{" "}
                      <span className="text-muted-foreground">{n.detail}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
        {option && !collecting && (offered || optionOn) && (
          <FormCheckbox
            label={option.label}
            checked={optionOn}
            onChange={setOptionOn}
            disabled={preview.isPending || run.isPending}
          />
        )}
        {prtg && !collecting && !!p?.prtg?.linked && (
          <div className="space-y-1 text-xs">
            <FormCheckbox
              label="Also remove from PRTG"
              checked={!!prtgOn}
              onChange={setPrtgOn}
              disabled={run.isPending}
            />
            {prtgOn && p.prtg.other > 0 && (
              <p className="pl-6 text-muted-foreground">
                {p.prtg.other} not created by Danbyte: paused instead.
              </p>
            )}
          </div>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={run.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={!p || free === 0 || run.isPending}
            onClick={(e) => {
              e.preventDefault()
              run.mutate()
            }}
          >
            <PendingLabel
              label={
                collecting ? "Add to change set" : `Delete ${free || ""}`.trim()
              }
              verb="Deleting…"
              pending={run.isPending}
              progress={progress}
              batches={batchCount(ids.length, IDS_PER_CALL)}
            />
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
