import { Fragment, useState, useSyncExternalStore } from "react"

import {
  authorName,
  pendingConflict,
  settleConflict,
  subscribeConflict,
  withChoices,
} from "@/lib/edit-conflict"
import type { PendingConflict } from "@/lib/edit-conflict"
import type { EditConflictBody, EditConflictField } from "@/lib/api"
import { timeAgo } from "@/components/cells/time-ago"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { cn } from "@/lib/utils"

/** Mounted once at the root; opens when a save meets somebody else's change. */
export function EditConflictHost() {
  const current = useSyncExternalStore(
    subscribeConflict,
    pendingConflict,
    () => null
  )
  if (!current) return null
  return <EditConflictDialog key={current.body.version} pending={current} />
}

/** Everyone behind the changes this form runs into: "Anna Holm", "Anna Holm
 *  and another user". */
function authors(body: EditConflictBody): string {
  const names = body.fields
    .filter((f) => f.sent && f.changed !== "yours" && !f.automatic)
    .map((f) => authorName(f.changed_by))
  const known = [...new Set(names)].filter((n) => n !== "Someone")
  if (known.length === 0) return authorName(body.changed_by)
  if (known.length === 1) return known[0]
  if (known.length > 3) return `${known.length} people`
  const list = known.map((n, i) => (i ? lower(n) : n))
  return `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`
}
/** "Another user" and "You" inside a sentence; a name stays a name. */
const lower = (n: string) =>
  n === "Another user" || n === "You" ? n.toLowerCase() : n

/** "Description", "Description and Tags", "Description, Tags and 3 more". */
function labels(
  fields: EditConflictField[],
  side: "yours" | "theirs",
  except: string[] = []
): string {
  const names = [
    ...new Set(
      fields.flatMap((f) => {
        const parts = f[`${side}_parts`]
        return parts?.length ? parts : [f.label]
      })
    ),
  ].filter((n) => !except.includes(n))
  const head = names.length > 4 ? names.slice(0, 3) : names
  const rest = names.length - head.length
  if (rest > 0) return `${head.join(", ")} and ${rest} more`
  if (head.length < 2) return head.join("")
  return `${head.slice(0, -1).join(", ")} and ${head[head.length - 1]}`
}

function EditConflictDialog({ pending }: { pending: PendingConflict }) {
  const { body, plan } = pending
  const [theirs, setTheirs] = useState<Set<string>>(() => new Set())
  const who = authors(body)
  const when = body.changed_at ? ` ${ago(body.changed_at)}` : ""
  const clash = plan.clashes.length > 0
  const kept = labels(
    plan.theirs,
    "theirs",
    plan.clashes.map((c) => c.label)
  )

  const save = () =>
    settleConflict({ do: "save", payload: withChoices(plan, theirs) })

  return (
    <Dialog open onOpenChange={(o) => !o && settleConflict({ do: "cancel" })}>
      <DialogContent size={clash ? "xl" : "md"} className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            {!body.comparable
              ? "This changed since you opened it"
              : clash
                ? who === "You"
                  ? "You changed this in another tab"
                  : `${who} changed the same ${plan.clashes.length === 1 ? "field" : "fields"}`
                : who === "You"
                  ? "You saved changes in another tab"
                  : `${who} saved changes too`}
          </DialogTitle>
          <DialogDescription className="text-pretty">
            {!body.comparable ? (
              "Danbyte was updated in between, so the changes can't be compared."
            ) : (
              <>
                {kept && (
                  <>
                    {who} changed {kept}
                    {when}.{" "}
                  </>
                )}
                {!clash && (
                  <>Your change is to {labels(plan.yours, "yours")}.</>
                )}
                {clash && kept && "That stays."}
                {clash && !kept && when && <>Saved{when}.</>}
              </>
            )}
          </DialogDescription>
        </DialogHeader>

        {clash && (
          <div className="grid grid-cols-[minmax(6rem,auto)_1fr_1fr] items-stretch gap-x-2 gap-y-2 text-[13px]">
            <span />
            <span className="px-3 text-xs text-muted-foreground">Yours</span>
            <span className="px-3 text-xs text-muted-foreground">
              {who === "You" ? "Other tab" : "Theirs"}
            </span>
            {plan.clashes.map((c) => (
              <Fragment key={c.id}>
                <span className="self-center pr-2 whitespace-nowrap">
                  {c.label}
                </span>
                <RadioGroup
                  aria-label={c.label}
                  className="col-span-2 grid-cols-subgrid"
                  value={theirs.has(c.id) ? "theirs" : "yours"}
                  onValueChange={(v) =>
                    setTheirs((s) => {
                      const next = new Set(s)
                      if (v === "theirs") next.add(c.id)
                      else next.delete(c.id)
                      return next
                    })
                  }
                >
                  <Choice id={`${c.id}-yours`} value="yours" text={c.yours} />
                  <Choice
                    id={`${c.id}-theirs`}
                    value="theirs"
                    text={c.theirs}
                  />
                </RadioGroup>
              </Fragment>
            ))}
          </div>
        )}

        <DialogFooter>
          <Button
            variant="outline"
            className="sm:mr-auto"
            onClick={() => settleConflict({ do: "reload" })}
          >
            Drop mine and reload
          </Button>
          <Button
            variant="ghost"
            onClick={() => settleConflict({ do: "cancel" })}
          >
            Back to editing
          </Button>
          <Button onClick={save} autoFocus>
            {!body.comparable ? "Save mine" : clash ? "Save" : "Keep both"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function ago(iso: string): string {
  const s = (Date.now() - new Date(iso).getTime()) / 1000
  if (s < 60) return "just now"
  const m = Math.floor(s / 60)
  if (m < 60) return m === 1 ? "a minute ago" : `${m} minutes ago`
  return timeAgo(iso)
}

function Choice({
  id,
  value,
  text,
}: {
  id: string
  value: string
  text: string
}) {
  return (
    <label
      htmlFor={id}
      className={cn(
        "flex min-w-0 cursor-pointer items-start gap-2 rounded-md border border-border px-3 py-2",
        "has-data-checked:border-primary/60 has-data-checked:bg-muted/50"
      )}
    >
      <RadioGroupItem id={id} value={value} className="mt-0.5" />
      <span
        className={cn("min-w-0 break-words", !text && "text-muted-foreground")}
      >
        {text || "Empty"}
      </span>
    </label>
  )
}
