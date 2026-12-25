import { useState } from "react"
import { useNavigate } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Copy, Trash2, X } from "lucide-react"
import { toast } from "sonner"

import { apiErrorMessage } from "@/lib/api"
import { useMe } from "@/lib/use-me"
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
import { Button } from "@/components/ui/button"

import { copyName, copyRule } from "./copy-rule"
import { hosts, run } from "./rule-dialog"
import { invalidateRules } from "./rules"
import type { RuleRow } from "./rules"

const count = (n: number) => `${n} ${n === 1 ? "rule" : "rules"}`

interface Refused {
  row: RuleRow
  why: string
}

/** One after the other, so a rule that is refused doesn't stop the rest. */
async function each(
  rows: RuleRow[],
  work: (r: RuleRow) => Promise<unknown>
): Promise<Refused[]> {
  const refused: Refused[] = []
  for (const row of rows)
    try {
      await work(row)
    } catch (err) {
      refused.push({ row, why: apiErrorMessage(err).replace(/^\w+: /, "") })
    }
  return refused
}

function sayRefused(what: string, refused: Refused[]) {
  if (refused.length)
    toast.error(`${count(refused.length)} not ${what}`, {
      description: refused.map((r) => `${r.row.name}: ${r.why}`).join("\n"),
      className: "whitespace-pre-line",
    })
}

/** What can be done with the ticked rules. */
export function RulesBulkBar({
  selected,
  rows,
  onCleared,
}: {
  selected: RuleRow[]
  /** Every rule, for the names that are taken. */
  rows: RuleRow[]
  onCleared: () => void
}) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const { canDo } = useMe()
  const [asking, setAsking] = useState(false)
  const mayTag = canDo("tag", "change")
  const mayAdd = canDo("compliancerule", "add")
  const mayDelete = canDo("compliancerule", "delete")

  const copies = selected.filter((r) => (r.tag ? mayTag : mayAdd))
  const goes = selected.filter(
    (r) => (r.tag && mayTag) || (r.check && mayDelete)
  )

  const copy = useMutation({
    mutationFn: async () => {
      const taken = new Set(rows.map((r) => r.name.toLowerCase()))
      const made: Awaited<ReturnType<typeof copyRule>>[] = []
      const refused = await each(copies, async (r) => {
        const name = copyName(r.name, taken)
        made.push(await copyRule(r, name, mayAdd))
        taken.add(name.toLowerCase())
      })
      return { made, refused }
    },
    onSuccess: ({ made, refused }) => {
      invalidateRules(qc)
      sayRefused("copied", refused)
      if (!made.length) return
      toast.success(
        made.length === 1
          ? "Copied. The copy is off until you turn it on."
          : `Copied ${count(made.length)}. The copies are off until you turn them on.`
      )
      onCleared()
      // A copy is there to be changed.
      if (made.length === 1 && selected.length === 1)
        void nav({
          to:
            made[0].kind === "tag"
              ? "/tag-rules/$id/edit"
              : "/compliance-rules/$id/edit",
          params: { id: made[0].id },
        })
    },
  })

  if (!selected.length) return null
  return (
    <>
      <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center">
        <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
          <span className="pl-2 text-xs font-medium whitespace-nowrap text-foreground">
            {selected.length} selected
          </span>
          <span className="h-4 w-px bg-border" />
          {copies.length > 0 && (
            <Button
              writes={
                copies[0].tag
                  ? "POST /api/tag-rules/"
                  : "POST /api/compliance-rules/"
              }
              size="sm"
              variant="ghost"
              className="h-7 px-2"
              disabled={copy.isPending}
              onClick={() => copy.mutate()}
            >
              <Copy className="mr-1 h-3 w-3" />
              {copy.isPending ? "Copying…" : "Duplicate"}
            </Button>
          )}
          {goes.length > 0 && (
            <Button
              writes={
                goes[0].tag
                  ? "DELETE /api/tag-rules/{}/"
                  : "DELETE /api/compliance-rules/{}/"
              }
              size="sm"
              variant="ghost"
              className="h-7 px-2 text-destructive hover:text-destructive"
              onClick={() => setAsking(true)}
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
      {asking && (
        <DeleteRules
          rows={goes}
          stay={selected.length - goes.length}
          may={{ tag: mayTag, check: mayDelete }}
          onClose={() => setAsking(false)}
          onDone={onCleared}
        />
      )}
    </>
  )
}

/** Names the rules, and what happens to the tags they have set. */
function DeleteRules({
  rows,
  stay,
  may,
  onClose,
  onDone,
}: {
  rows: RuleRow[]
  /** Ticked rules this person may not delete. */
  stay: number
  may: { tag: boolean; check: boolean }
  onClose: () => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () =>
      each(rows, (r) =>
        run("delete", r, !!r.tag && may.tag, !!r.check && may.check)
      ),
    onSuccess: (refused) => {
      const gone = rows.length - refused.length
      if (gone) toast.success(`Deleted ${count(gone)}`)
      sayRefused("deleted", refused)
      invalidateRules(qc)
      onClose()
      onDone()
    },
  })
  return (
    <AlertDialog open onOpenChange={(o) => !o && !m.isPending && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {count(rows.length)}?</AlertDialogTitle>
          <AlertDialogDescription>
            This can't be undone.
            {stay > 0 &&
              ` ${count(stay)} ${stay === 1 ? "stays" : "stay"}. You don't have the right to delete ${stay === 1 ? "it" : "them"}.`}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <ul className="max-h-60 divide-y divide-border overflow-y-auto rounded-md border border-border">
          {rows.map((r) => (
            <li key={r.id} className="px-3 py-2">
              <span className="block text-[13px] font-medium">{r.name}</span>
              <span className="block text-[12px] text-muted-foreground">
                {goesWith(r, may)}
              </span>
            </li>
          ))}
        </ul>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={m.isPending}
            onClick={(e) => {
              e.preventDefault()
              m.mutate()
            }}
          >
            {m.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function goesWith(r: RuleRow, may: { tag: boolean; check: boolean }): string {
  const out: string[] = []
  if (r.tag && may.tag)
    out.push(
      !r.tag.hosts
        ? "No host has a tag of this rule."
        : r.tag.keep
          ? `Its tags stay on ${hosts(r.tag.hosts)}, as if set by hand.`
          : `Its tags are removed from ${hosts(r.tag.hosts)}.`
    )
  if (r.check && may.check) {
    const own = (r.check.fail_tagged ?? 0) + (r.check.pass_tagged ?? 0)
    if (own) out.push(`Its tags are removed from ${hosts(own)}.`)
    out.push(
      r.tag ? "Its check goes too." : "Nothing is checked against it any more."
    )
  }
  if (r.tag && !may.tag)
    out.push("Its tags stay. You don't have the right to change tags.")
  if (r.tag && r.check && !may.check)
    out.push(
      "Its check stays. You don't have the right to delete compliance rules."
    )
  return out.join(" ")
}
