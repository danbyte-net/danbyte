import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import { Redo2, Undo2 } from "lucide-react"

import { api } from "@/lib/api"
import type { ChangeSet, ChangeSetChange } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { invalidateChangeSets } from "@/components/change-sets/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"

// Undoing a merged change set (docs/features/change-sets.md#undo-a-merge): a
// change set of its own, prepared by the server, reviewed and merged like any
// other. These are the parts only an undo has.

/** Undo a merged set, or merge an undone one again: prepares that, or opens
 * the one already being prepared. Nothing happens before it is confirmed. */
export function UndoButton({
  set,
  hidden,
}: {
  set: ChangeSet
  /** The set holds changes this person can't see. */
  hidden: boolean
}) {
  const { canDo } = useMe()
  const nav = useNavigate()
  const qc = useQueryClient()
  const prepare = useMutation({
    mutationFn: () =>
      api<ChangeSet>(`/api/change-sets/${set.id}/undo/`, { method: "POST" }),
    onSuccess: (round) => {
      invalidateChangeSets(qc)
      void nav({ to: "/change-sets/$id", params: { id: round.id } })
    },
    onError: (e) => apiErrorToast(e),
  })
  if (
    hidden ||
    !set.undo ||
    (set.undo.blocked && !set.undo.open) ||
    !canDo("changeset", "add") ||
    !canDo("changeset", "change")
  )
    return null
  const Icon = set.undo.redo ? Redo2 : Undo2
  return (
    <Button
      variant="outline"
      size="sm"
      disabled={prepare.isPending}
      onClick={() => prepare.mutate()}
    >
      <Icon className="h-3.5 w-3.5" />
      {prepare.isPending
        ? "Preparing…"
        : set.undo.redo
          ? "Merge again"
          : "Undo merge"}
    </Button>
  )
}

/** What an undo's own controls are called; `set` is one or merges again. */
export function roundWords(set: ChangeSet) {
  const name = set.origin?.name ?? set.name
  return set.redo
    ? {
        title: `Merge ${name} again?`,
        verb: "Merge again",
        busy: "Merging",
        done: `Merged ${name} again`,
      }
    : {
        title: `Undo ${name}?`,
        verb: "Undo",
        busy: "Undoing",
        done: `Undid ${name}`,
      }
}

function SetLink({ to }: { to: { id: string; name: string } }) {
  return (
    <Link
      to="/change-sets/$id"
      params={{ id: to.id }}
      className="font-medium text-foreground underline underline-offset-2"
    >
      {to.name}
    </Link>
  )
}

/** Where a set stands with its undo, in a line: until when it can be undone or
 * merged again, or why not, and the one being prepared. On an undo itself,
 * which set it belongs to and what it can't bring back. */
export function UndoWord({
  set,
  changes,
}: {
  set: ChangeSet
  changes: ChangeSetChange[]
}) {
  const { formatDate } = useDateFormat()
  const line = "mb-3 text-[13px] text-muted-foreground"
  if (set.origin) {
    const lost = changes.filter((c) => c.lost.length > 0)
    const done = set.state === "merged"
    return (
      <div className="mb-3 grid gap-2 text-[13px]">
        <p className="text-muted-foreground">
          {set.redo
            ? done
              ? "This merged "
              : "This merges "
            : done
              ? "This undid "
              : "This undoes "}
          <SetLink to={set.origin} />
          {set.redo ? " again." : "."}
        </p>
        {lost.length > 0 && (
          <div className="flex items-baseline gap-2">
            <Badge variant="warning">Can’t be brought back</Badge>
            <ul className="min-w-0">
              {lost.map((c) => (
                <li key={c.id}>
                  {c.name}: {c.lost.join(", ")}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    )
  }
  if (!set.undo) return null
  if (set.undo.open)
    return (
      <p className={`${line} flex items-center gap-2`}>
        <span>
          Not done yet: <SetLink to={set.undo.open} />
        </span>
        <Badge variant="info">{set.undo.open.state_label}</Badge>
      </p>
    )
  return (
    <p className={line}>
      {set.undo.blocked ||
        `Can be ${set.undo.redo ? "merged again" : "undone"} until ${formatDate(
          set.undo.until ?? ""
        )}.`}
    </p>
  )
}

export type Settle = (field: string, keep: "mine" | "live" | "ask") => void

/** What stays because of a choice, in a line. */
export function keptText(c: Pick<ChangeSetChange, "kept">): string {
  if (!c.kept) return ""
  if (!c.kept.chosen) return `Kept for ${c.kept.for}`
  return c.kept.also ? `Also keeps ${c.kept.also}` : "Stays as it is"
}

/** A new object the undo would delete, though somebody edited it since or uses
 * it now: what they did, and the choice. Once it is kept, what stays with it
 * and the way back. */
export function KeepOrDelete({
  c,
  settle,
  pending,
}: {
  c: Pick<ChangeSetChange, "conflicts" | "kept" | "errors" | "status">
  settle?: Settle
  pending: boolean
}) {
  const value = (v: string) =>
    v || <span className="text-muted-foreground">Empty</span>
  // Kept, or against another choice: the edits are no longer the question.
  const open = !c.kept && !c.errors.length
  const used = c.conflicts.filter((x) => open && x.label === "Used by")
  const edited = c.conflicts.filter((x) => open && x.label !== "Used by")
  const choice = (
    label: string,
    keep: "mine" | "live" | "ask",
    variant: "outline" | "destructive" = "outline"
  ) => (
    <Button
      size="sm"
      variant={variant}
      className="h-7"
      disabled={pending}
      onClick={() => settle?.("object", keep)}
    >
      {label}
    </Button>
  )
  return (
    <div className="grid gap-3 text-[13px]">
      {c.errors.map((e) => (
        <p key={e}>{e}</p>
      ))}
      {c.kept && <p>{keptText(c)}.</p>}
      {used.map((x) => (
        <p key={x.live}>
          Used by {x.live}. Deleting it takes these along or leaves them without
          it.
        </p>
      ))}
      {edited.length > 0 && (
        <SimpleTable
          columns={[
            { id: "field", header: "Edited since", cell: (x) => x.label },
            { id: "was", header: "As merged", cell: (x) => value(x.was) },
            {
              id: "now",
              header: "Now",
              flex: true,
              cell: (x) => value(x.live),
            },
          ]}
          data={edited}
          getRowKey={(x) => x.label}
        />
      )}
      {settle && (!c.kept || c.kept.chosen) && (
        <div className="flex gap-1.5">
          {c.kept ? choice("Don’t keep it", "ask") : choice("Keep it", "live")}
          {open && choice("Delete it anyway", "mine", "destructive")}
        </div>
      )}
    </div>
  )
}
