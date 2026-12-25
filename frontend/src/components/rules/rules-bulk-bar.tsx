import { useState } from "react"
import { useNavigate } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Copy, Power, PowerOff, Trash2, X } from "lucide-react"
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
import { hosts, run, turnOn } from "./rule-dialog"
import type { What } from "./rule-dialog"
import { invalidateRules, isOn } from "./rules"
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
  const [asking, setAsking] = useState<What | null>(null)
  const mayTag = canDo("tag", "change")
  const mayCheck = canDo("compliancerule", "change")
  const mayAdd = canDo("compliancerule", "add")
  const mayDelete = canDo("compliancerule", "delete")

  const copies = selected.filter((r) => (r.tag ? mayTag : mayAdd))
  const goes = selected.filter(
    (r) => (r.tag && mayTag) || (r.check && mayDelete)
  )

  const mine = selected.filter(
    (r) => (r.tag && mayTag) || (r.check && mayCheck)
  )
  const off = mine.filter((r) => !isOn(r))
  // Of a line only the half this person may change counts.
  const on = mine.filter(
    (r) => (r.tag?.enabled && mayTag) || (r.check?.enabled && mayCheck)
  )

  const start = useMutation({
    mutationFn: () => each(off, (r) => turnOn(r, mayTag)),
    onSuccess: (refused) => {
      const done = off.length - refused.length
      if (done) toast.success(`Turned on ${count(done)}`)
      sayRefused("turned on", refused)
      invalidateRules(qc)
      onCleared()
    },
  })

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
          {off.length > 0 && (
            <Button
              writes={writeOf("PATCH", off[0])}
              size="sm"
              variant="ghost"
              className="h-7 px-2"
              disabled={start.isPending}
              onClick={() => start.mutate()}
            >
              <Power className="mr-1 h-3 w-3" />
              {start.isPending ? "Turning on…" : "Turn on"}
            </Button>
          )}
          {on.length > 0 && (
            <Button
              writes={writeOf("PATCH", on[0])}
              size="sm"
              variant="ghost"
              className="h-7 px-2"
              onClick={() => setAsking("off")}
            >
              <PowerOff className="mr-1 h-3 w-3" /> Turn off
            </Button>
          )}
          {goes.length > 0 && (
            <Button
              writes={writeOf("DELETE", goes[0])}
              size="sm"
              variant="ghost"
              className="h-7 px-2 text-destructive hover:text-destructive"
              onClick={() => setAsking("delete")}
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
        <AskRules
          what={asking}
          rows={asking === "delete" ? goes : on}
          stay={asking === "delete" ? selected.length - goes.length : 0}
          may={{
            tag: mayTag,
            check: asking === "delete" ? mayDelete : mayCheck,
          }}
          onClose={() => setAsking(null)}
          onDone={onCleared}
        />
      )}
    </>
  )
}

const writeOf = (method: string, r: RuleRow) =>
  `${method} /api/${r.tag ? "tag-rules" : "compliance-rules"}/{}/`

/** The halves of a line that are deleted or turned off: only what is on can be. */
const halves = (
  what: What,
  r: RuleRow,
  may: { tag: boolean; check: boolean }
) => ({
  tag: !!r.tag && may.tag && (what === "delete" || r.tag.enabled),
  check: !!r.check && may.check && (what === "delete" || r.check.enabled),
})

/** Names the rules, and what happens to the tags they have set. */
function AskRules({
  what,
  rows,
  stay,
  may,
  onClose,
  onDone,
}: {
  what: What
  rows: RuleRow[]
  /** Ticked rules this person may not delete. */
  stay: number
  may: { tag: boolean; check: boolean }
  onClose: () => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  const verb = what === "delete" ? "Delete" : "Turn off"
  const done = what === "delete" ? "Deleted" : "Turned off"
  const m = useMutation({
    mutationFn: () =>
      each(rows, (r) => {
        const { tag, check } = halves(what, r, may)
        return run(what, r, tag, check)
      }),
    onSuccess: (refused) => {
      const gone = rows.length - refused.length
      if (gone) toast.success(`${done} ${count(gone)}`)
      sayRefused(done.toLowerCase(), refused)
      invalidateRules(qc)
      onClose()
      onDone()
    },
  })
  return (
    <AlertDialog open onOpenChange={(o) => !o && !m.isPending && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {verb} {count(rows.length)}?
          </AlertDialogTitle>
          <AlertDialogDescription>
            {what === "delete"
              ? "This can't be undone."
              : "You can turn them on again."}
            {stay > 0 &&
              ` ${count(stay)} ${stay === 1 ? "stays" : "stay"}. You don't have the right to delete ${stay === 1 ? "it" : "them"}.`}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <ul className="max-h-60 divide-y divide-border overflow-y-auto rounded-md border border-border">
          {rows.map((r) => (
            <li key={r.id} className="px-3 py-2">
              <span className="block text-[13px] font-medium">{r.name}</span>
              <span className="block text-[12px] text-muted-foreground">
                {goesWith(what, r, may)}
              </span>
            </li>
          ))}
        </ul>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant={what === "delete" ? "destructive" : "default"}
            disabled={m.isPending}
            onClick={(e) => {
              e.preventDefault()
              m.mutate()
            }}
          >
            {!m.isPending
              ? verb
              : what === "delete"
                ? "Deleting…"
                : "Turning off…"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function goesWith(
  what: What,
  r: RuleRow,
  may: { tag: boolean; check: boolean }
): string {
  const out: string[] = []
  const { tag, check } = halves(what, r, may)
  if (r.tag && tag)
    out.push(
      !r.tag.hosts
        ? "No host has a tag of this rule."
        : r.tag.keep
          ? `Its tags stay on ${hosts(r.tag.hosts)}, as if set by hand.`
          : `Its tags are removed from ${hosts(r.tag.hosts)}.`
    )
  if (r.check && check) {
    const own = (r.check.fail_tagged ?? 0) + (r.check.pass_tagged ?? 0)
    if (own) out.push(`Its tags are removed from ${hosts(own)}.`)
    out.push(
      r.tag && tag
        ? what === "delete"
          ? "Its check goes too."
          : "Its check is turned off too."
        : what === "delete"
          ? "Nothing is checked against it any more."
          : "Nothing is checked against it until you turn it on again."
    )
  }
  const left = (half?: { enabled: boolean }) =>
    !!half && (what === "delete" || half.enabled)
  if (left(r.tag) && !may.tag)
    out.push("Its tags stay. You don't have the right to change tags.")
  if (r.tag && left(r.check) && !may.check)
    out.push(
      `Its check stays. You don't have the right to ${what === "delete" ? "delete" : "change"} compliance rules.`
    )
  return out.join(" ")
}
