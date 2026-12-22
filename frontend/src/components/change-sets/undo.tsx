import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import { Undo2 } from "lucide-react"

import { api } from "@/lib/api"
import type { ChangeSet, ChangeSetChange, ChangeSetConflict } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { TimeCell } from "@/components/cells/time-ago"
import { invalidateChangeSets } from "@/components/change-sets/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"

// Undoing a merged change set (docs/features/change-sets.md#undo-a-merge): a
// change set of its own, prepared by the server, reviewed and merged like any
// other. These are the parts only an undo has.

/** Prepares the undo and opens it. Nothing is put back yet. */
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
    onSuccess: (undo) => {
      invalidateChangeSets(qc)
      void nav({ to: "/change-sets/$id", params: { id: undo.id } })
    },
    onError: (e) => apiErrorToast(e),
  })
  if (
    hidden ||
    !set.undo ||
    set.undo.blocked ||
    set.undone_by?.state === "merged" ||
    !canDo("changeset", "add") ||
    !canDo("changeset", "change")
  )
    return null
  return (
    <Button
      variant="outline"
      size="sm"
      disabled={prepare.isPending}
      onClick={() => prepare.mutate()}
    >
      <Undo2 className="h-3.5 w-3.5" />
      {prepare.isPending ? "Preparing…" : "Undo merge"}
    </Button>
  )
}

/** Where a set stands with its undo, in a line: until when it can be undone or
 * why not, who undid it, and on the undo itself what it can't bring back. */
export function UndoWord({
  set,
  changes,
}: {
  set: ChangeSet
  changes: ChangeSetChange[]
}) {
  const { formatDate } = useDateFormat()
  const line = "mb-3 text-[13px] text-muted-foreground"
  if (set.undoes) {
    const lost = changes.filter((c) => c.lost.length > 0)
    return (
      <div className="mb-3 grid gap-2 text-[13px]">
        <p className="text-muted-foreground">
          Puts back what was there before{" "}
          <Link
            to="/change-sets/$id"
            params={{ id: set.undoes.id }}
            className="link"
          >
            {set.undoes.name}
          </Link>
          .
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
  if (set.state !== "merged" || !set.undo) return null
  const by = set.undone_by
  if (by)
    return (
      <p className={line}>
        {by.state === "merged" ? "Undone by " : "An undo is being prepared: "}
        {by.state === "merged" && `${by.by ?? "somebody"} in `}
        <Link to="/change-sets/$id" params={{ id: by.id }} className="link">
          {by.name}
        </Link>
        {by.at && (
          <>
            {" "}
            <TimeCell iso={by.at} />
          </>
        )}
      </p>
    )
  return (
    <p className={line}>
      {set.undo.blocked ||
        `Can be undone until ${formatDate(set.undo.until ?? "")}.`}
    </p>
  )
}

/** A new object the undo would delete, though somebody edited it since or uses
 * it now: what they did, and the choice. */
export function KeepOrDelete({
  conflicts,
  settle,
  pending,
}: {
  conflicts: ChangeSetConflict[]
  settle?: (field: string, keep: "mine" | "live") => void
  pending: boolean
}) {
  const value = (v: string) =>
    v || <span className="text-muted-foreground">Empty</span>
  const used = conflicts.filter((c) => c.label === "Used by")
  const edited = conflicts.filter((c) => c.label !== "Used by")
  return (
    <div className="grid gap-3 text-[13px]">
      {used.map((c) => (
        <p key={c.live}>
          Used by {c.live}. Deleting it takes these along or leaves them without
          it.
        </p>
      ))}
      {edited.length > 0 && (
        <SimpleTable
          columns={[
            { id: "field", header: "Edited since", cell: (c) => c.label },
            { id: "was", header: "As merged", cell: (c) => value(c.was) },
            {
              id: "now",
              header: "Now",
              flex: true,
              cell: (c) => value(c.live),
            },
          ]}
          data={edited}
          getRowKey={(c) => c.label}
        />
      )}
      {settle && (
        <div className="flex gap-1.5">
          <Button
            size="sm"
            variant="outline"
            className="h-7"
            disabled={pending}
            onClick={() => settle("object", "live")}
          >
            Keep it
          </Button>
          <Button
            size="sm"
            variant="destructive"
            className="h-7"
            disabled={pending}
            onClick={() => settle("object", "mine")}
          >
            Delete it anyway
          </Button>
        </div>
      )}
    </div>
  )
}
