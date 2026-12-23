import { useState } from "react"
import { Link, useNavigate } from "@tanstack/react-router"
import { ChevronRight, Eye } from "lucide-react"

import type { ChangeSetChange } from "@/lib/api"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { AskAbout } from "@/components/change-sets/activity"
import { DIFF_NEW, DiffValues } from "@/components/diff-value"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

// What a change set does, to read without opening it: what is added, changed
// and deleted, by name, with what tells it apart
// (docs/features/change-sets.md#what-changes).

type Kind = "create" | "restore" | "update" | "delete"

const KINDS: { kind: Kind; label: string; sign: string; className: string }[] =
  [
    { kind: "create", label: "Added", sign: "+", className: DIFF_NEW },
    { kind: "restore", label: "Brought back", sign: "+", className: DIFF_NEW },
    {
      kind: "update",
      label: "Changed",
      sign: "~",
      className: "text-muted-foreground",
    },
    {
      kind: "delete",
      label: "Deleted",
      sign: "−",
      className: "text-red-600 dark:text-red-400",
    },
  ]

/** More of one type at one site than this are one line, that opens. */
const FEW = 4
/** An opened line lists this many; the Changes tab has them all. */
const SHOWN = 50

interface Group {
  key: string
  changes: ChangeSetChange[]
}

export function groupsOf(changes: ChangeSetChange[]): Group[] {
  const by = new Map<string, Group>()
  for (const c of changes) {
    const key = `${c.object_type}|${c.site}`
    const g = by.get(key)
    if (g) g.changes.push(c)
    else by.set(key, { key, changes: [c] })
  }
  return [...by.values()]
}

/** "40 cables at Utrecht, between sw-01 and sw-06". */
export function groupText({ changes }: Group): string {
  const { type_many, site } = changes[0]
  const devices = [...new Set(changes.flatMap((c) => c.between))].sort((a, b) =>
    a.localeCompare(b, undefined, { numeric: true })
  )
  const between =
    devices.length === 2
      ? `, between ${devices[0]} and ${devices[1]}`
      : devices.length > 2
        ? `, between ${devices.length} devices: ${devices[0]} to ${devices.at(-1)}`
        : ""
  return `${changes.length} ${type_many}${site ? ` at ${site}` : ""}${between}`
}

function Name({ c, linked }: { c: ChangeSetChange; linked: boolean }) {
  const route = OBJECT_DETAIL_ROUTES[c.object_type]
  const born = c.kind === "create" || c.kind === "restore"
  if (!route || !c.object_id || (born && !linked))
    return <span className="font-medium">{c.name}</span>
  return (
    <Link
      to={route}
      params={{ id: c.object_id }}
      className="link font-medium no-underline"
    >
      {c.name}
    </Link>
  )
}

function One({
  c,
  sign,
  className,
  linked,
  set,
}: {
  c: ChangeSetChange
  sign: string
  className: string
  linked: boolean
  set: string
}) {
  const also = c.also.map((a) => `${a.count} ${a.label}`).join(", ")
  const said = [
    ...c.facts,
    also && (c.kind === "delete" ? `also deletes ${also}` : `with ${also}`),
  ]
    .filter(Boolean)
    .join(" · ")
  return (
    <li className="flex gap-2 px-3 py-2 text-[13px]">
      <span aria-hidden className={cn("num w-3 shrink-0", className)}>
        {sign}
      </span>
      <div className="min-w-0">
        <span className="text-muted-foreground">{c.type_label} </span>
        <Name c={c} linked={linked} />
        {said && <span className="text-muted-foreground">, {said}</span>}
        {c.kind === "update" && (
          <ul className="mt-0.5 grid gap-0.5">
            {c.display.map((d) => (
              <li key={d.field}>
                <span className="text-muted-foreground">{d.label}: </span>
                <DiffValues from={d.from} to={d.to} />
              </li>
            ))}
          </ul>
        )}
      </div>
      <span className="-my-1 ml-auto shrink-0">
        <AskAbout set={set} change={c} />
      </span>
    </li>
  )
}

function Folded({
  group,
  sign,
  className,
  children,
}: {
  group: Group
  sign: string
  className: string
  children: React.ReactNode
}) {
  const [open, setOpen] = useState(false)
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-[13px] hover:bg-muted/50"
      >
        <span aria-hidden className={cn("num w-3 shrink-0", className)}>
          {sign}
        </span>
        <span className="font-medium">{groupText(group)}</span>
        <ChevronRight
          className={cn(
            "h-3.5 w-3.5 text-muted-foreground transition-transform",
            open && "rotate-90"
          )}
        />
      </button>
      {open && <ul className="border-t border-border pl-4">{children}</ul>}
    </li>
  )
}

export function WhatChanges({
  set,
  changes,
  hidden,
  looking,
  onLook,
}: {
  /** The change set's id. */
  set: string
  changes: ChangeSetChange[]
  /** Changes the reader can't see. */
  hidden: number
  /** The pages show the set now, so new objects have pages too. */
  looking: boolean
  /** Show the pages as the set makes them, or stop; absent when they can't. */
  onLook?: (on: boolean) => void
}) {
  const nav = useNavigate()
  const kept = changes.filter((c) => !c.kept)
  const see = () => {
    onLook?.(!looking)
    if (looking) return
    // Where it can be seen best: the page of the first thing that will be there.
    const c = kept.find(
      (x) => x.kind !== "delete" && OBJECT_DETAIL_ROUTES[x.object_type]
    )
    const route = c && OBJECT_DETAIL_ROUTES[c.object_type]
    if (route && c.object_id)
      void nav({ to: route, params: { id: c.object_id } } as never)
  }
  return (
    <section>
      <div className="mb-2 flex items-center justify-between gap-3">
        <h2 className="text-[11px] font-semibold tracking-wide text-foreground uppercase">
          What changes
        </h2>
        {onLook && (
          <Button variant="outline" size="sm" onClick={see}>
            <Eye className="h-3.5 w-3.5" />
            {looking ? "Back to live" : "See it in Danbyte"}
          </Button>
        )}
      </div>
      <div className="grid gap-3">
        {KINDS.map(({ kind, label, sign, className }) => {
          const some = kept.filter((c) => c.kind === kind)
          if (!some.length) return null
          const item = (c: ChangeSetChange) => (
            <One
              key={c.id}
              c={c}
              sign={sign}
              className={className}
              linked={looking}
              set={set}
            />
          )
          return (
            <div
              key={kind}
              className="overflow-hidden rounded-lg border border-border bg-card"
            >
              <h3 className="border-b border-border bg-muted/30 px-3 py-1.5 text-xs font-medium">
                {label}{" "}
                <span className="num text-muted-foreground">{some.length}</span>
              </h3>
              <ul className="divide-y divide-border">
                {groupsOf(some).map((g) =>
                  g.changes.length > FEW ? (
                    <Folded
                      key={g.key}
                      group={g}
                      sign={sign}
                      className={className}
                    >
                      {g.changes.slice(0, SHOWN).map(item)}
                      {g.changes.length > SHOWN && (
                        <li className="px-3 py-2 text-[13px] text-muted-foreground">
                          {g.changes.length - SHOWN} more under Changes
                        </li>
                      )}
                    </Folded>
                  ) : (
                    g.changes.map(item)
                  )
                )}
              </ul>
            </div>
          )
        })}
        {!kept.length && (
          <p className="text-[13px] text-muted-foreground">Nothing yet.</p>
        )}
        {hidden > 0 && (
          <p className="text-[13px] text-destructive">
            And {hidden} more you can’t see
          </p>
        )}
      </div>
    </section>
  )
}
