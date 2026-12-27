import { useState } from "react"
import { ExternalLink } from "lucide-react"

import type { ChangeSet, ChangeSetAsk, ChangeSetChanges } from "@/lib/api"
import { dayIn, daysBetween, useDateFormat } from "@/lib/datetime"
import { browserZone } from "@/lib/zones"
import { TimeCell } from "@/components/cells/time-ago"
import { KvCard } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { FormTextarea } from "@/components/forms"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { PersonLink } from "@/components/user-avatar"
import { ChangeSetActivityList } from "@/components/change-sets/activity"
import { Stuck } from "@/components/change-sets/stuck"
import { WhatChanges } from "@/components/change-sets/what-changes"
import { FIELD_LABELS, RISKS } from "@/components/change-sets/plan"

// Which approvals a set needs, who gave them, and what a person who doesn't
// edit decides on (docs/features/change-sets.md#approval).

const RISK = {
  low: "secondary",
  medium: "warning",
  high: "destructive",
} as const

export function RiskBadge({ risk }: { risk: ChangeSet["risk"] }) {
  if (!risk) return null
  return (
    <Badge variant={RISK[risk]}>
      {RISKS.find((r) => r.value === risk)?.label}
    </Badge>
  )
}

/** "22 Dec 2026 22:00 to 23:30", the date once when it is one evening. */
export function usePlannedTime(set: ChangeSet | undefined): string {
  const f = useDateFormat()
  const { planned_from: from, planned_to: to } = set ?? {}
  if (!from || !to) return ""
  return f.formatSpan(from, to)
}

/** How the planned time relates to now: "Starts in 23 h", "Now". */
export function plannedState(
  from: string,
  to: string,
  now: number = Date.now(),
  /** Whose days "today" and "yesterday" are. */
  zone: string = browserZone()
): { label: string; variant: "secondary" | "success" | "warning" } {
  const start = new Date(from).getTime()
  const end = new Date(to).getTime()
  const minutes = Math.ceil((start - now) / 60_000)
  if (now < start)
    return {
      label:
        minutes < 60
          ? `Starts in ${minutes} min`
          : minutes < 48 * 60
            ? `Starts in ${Math.round(minutes / 60)} h`
            : `Starts in ${Math.round(minutes / 1440)} days`,
      variant: "secondary",
    }
  if (now <= end) return { label: "Now", variant: "success" }
  const day = (t: number) => dayIn(t, zone)
  const days = daysBetween(day(end), day(now))
  return {
    label:
      days === 0
        ? "Was earlier today"
        : days === 1
          ? "Was yesterday"
          : `Was ${days} days ago`,
    variant: "warning",
  }
}

function PlannedBadge({ set }: { set: ChangeSet }) {
  const { settings } = useDateFormat()
  if (!set.planned_from || !set.planned_to) return null
  const s = plannedState(
    set.planned_from,
    set.planned_to,
    Date.now(),
    settings.timezone
  )
  return <Badge variant={s.variant}>{s.label}</Badge>
}

const isAsked = (state: ChangeSet["state"]) =>
  state === "submitted" || state === "approved"

const left = (a: ChangeSetAsk) => a.people - a.given.length

function askColumns(state: ChangeSet["state"]): SimpleColumn<ChangeSetAsk>[] {
  return [
    {
      id: "kind",
      header: "Approval",
      cell: (a) => <span className="font-medium">{a.label}</span>,
    },
    {
      id: "state",
      header: "Status",
      cell: (a) =>
        left(a) <= 0 ? (
          <Badge variant="success">Approved</Badge>
        ) : (
          <Badge variant={isAsked(state) ? "warning" : "secondary"}>
            {a.people > 1
              ? `${a.given.length} of ${a.people}`
              : isAsked(state)
                ? "Waiting"
                : state === "open"
                  ? "Needed"
                  : "Not given"}
          </Badge>
        ),
    },
    {
      id: "from",
      header: "From",
      cell: (a) => a.group || "Anybody with the right",
    },
    {
      id: "why",
      header: "Asked by the rule",
      cell: (a) => (
        <span className="grid gap-0.5 text-muted-foreground">
          {a.why.map((w) => (
            <span key={w}>{w}</span>
          ))}
        </span>
      ),
    },
    {
      id: "by",
      header: "Approved by",
      flex: true,
      cell: (a) => (
        <span className="grid gap-0.5">
          {a.given.map((g) => (
            <span key={g.by + g.at}>
              <PersonLink name={g.by} id={g.by_id} /> <TimeCell iso={g.at} />
              {g.comment && (
                <span className="whitespace-pre-wrap text-muted-foreground">
                  {" · "}
                  {g.comment}
                </span>
              )}
            </span>
          ))}
          {a.stuck && <Stuck stuck={a.stuck} />}
          {!a.given.length && !a.stuck && "-"}
        </span>
      ),
    },
  ]
}

/** One line per approval the set needs. */
export function ApprovalsTable({
  asks,
  state,
}: {
  asks: ChangeSetAsk[]
  state: ChangeSet["state"]
}) {
  return (
    <SimpleTable
      columns={askColumns(state)}
      data={asks}
      getRowKey={(a) => `${a.kind}:${a.group}`}
    />
  )
}

/** Whether the set says more than its name: then it has an Overview. */
export function hasPlan(set: ChangeSet): boolean {
  return !!(
    set.risk ||
    set.planned_from ||
    set.impact ||
    set.rollback ||
    set.change_number ||
    set.change_url
  )
}

function sitesText(sites: ChangeSetChanges["sites"]): string {
  const names = [
    ...sites.names,
    ...(sites.shared ? ["Shared by all sites"] : []),
  ]
  return names.join(", ")
}

/** The set for somebody who decides without reading the changes. */
export function ChangeSetOverview({
  set,
  data,
  looking,
  onLook,
  onActivity,
}: {
  set: ChangeSet
  data: ChangeSetChanges
  looking: boolean
  onLook?: (on: boolean) => void
  /** To the whole activity. */
  onActivity: () => void
}) {
  const time = usePlannedTime(set)
  const live = ["open", "submitted", "approved"].includes(set.state)
  const { approval } = data
  // Asked for and empty: named, so the author sees what is still to do.
  const empty = (f: (typeof approval.missing)[number]) =>
    approval.missing.includes(f) && (
      <span className="text-muted-foreground">To be filled in</span>
    )
  const rows: (KvRow | false)[] = [
    {
      label: "What it does",
      value: (
        <span className="grid gap-0.5">
          {data.plainly.map((s) => (
            <span key={s}>{s}</span>
          ))}
          {!data.plainly.length && "Nothing yet"}
          {data.hidden > 0 && (
            <span className="text-destructive">
              And {data.hidden} more you can’t see
            </span>
          )}
        </span>
      ),
    },
    // One site is in the sentence already, and the description in the header.
    (data.sites.names.length > 1 || data.sites.shared) && {
      label: "Sites",
      value: sitesText(data.sites),
    },
    approval.missing.includes("description") && {
      label: FIELD_LABELS.description,
      value: empty("description"),
    },
    (!!set.risk || approval.missing.includes("risk")) && {
      label: "Risk",
      value: empty("risk") || <RiskBadge risk={set.risk} />,
    },
    (!!time || approval.business) && {
      label: FIELD_LABELS.planned,
      value: empty("planned") || (
        <span className="num inline-flex items-center gap-2">
          {time || "Any time"}
          {live && <PlannedBadge set={set} />}
        </span>
      ),
    },
    (!!set.impact || approval.missing.includes("impact")) && {
      label: FIELD_LABELS.impact,
      value: empty("impact") || (
        <span className="whitespace-pre-wrap">{set.impact}</span>
      ),
    },
    (!!set.rollback || approval.missing.includes("rollback")) && {
      label: FIELD_LABELS.rollback,
      value: empty("rollback") || (
        <span className="whitespace-pre-wrap">{set.rollback}</span>
      ),
    },
    (!!set.change_number ||
      !!set.change_url ||
      approval.missing.includes("change_number")) && {
      label: FIELD_LABELS.change_number,
      value:
        empty("change_number") ||
        (set.change_url ? (
          <a
            href={set.change_url}
            target="_blank"
            rel="noreferrer"
            className="link inline-flex items-center gap-1"
          >
            {set.change_number || "Open"}
            <ExternalLink className="h-3 w-3" />
          </a>
        ) : (
          set.change_number
        )),
    },
    !!set.tell?.length && {
      label: "Also told",
      value: set.tell.map((t) => t.name).join(", "),
    },
  ]
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      <KvCard title="The change" rows={rows.filter((r) => r !== false)} />
      <WhatChanges
        changes={data.changes}
        hidden={data.hidden}
        set={set.id}
        looking={looking}
        onLook={onLook}
      />
      {approval.asks.length > 0 && (
        <section>
          <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
            Approvals
          </h2>
          <ApprovalsTable asks={approval.asks} state={set.state} />
        </section>
      )}
      <ChangeSetActivityList id={set.id} onAll={onActivity} />
    </div>
  )
}

/** A step somebody may take, or why not. */
export function GatedButton({
  label,
  busy,
  blocked,
  pending = false,
  onClick,
}: {
  label: string
  busy?: string
  blocked: string
  pending?: boolean
  onClick: () => void
}) {
  const button = (
    <Button size="sm" disabled={!!blocked || pending} onClick={onClick}>
      {pending ? (busy ?? label) : label}
    </Button>
  )
  if (!blocked) return button
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0} className="inline-flex">
          {button}
        </span>
      </TooltipTrigger>
      <TooltipContent>{blocked}</TooltipContent>
    </Tooltip>
  )
}

/** The business approval: what, when, and a word if there is one to say. */
export function DecideDialog({
  set,
  data,
  pending,
  onConfirm,
  onClose,
}: {
  set: ChangeSet
  data: ChangeSetChanges
  pending: boolean
  onConfirm: (comment: string) => void
  onClose: () => void
}) {
  const time = usePlannedTime(set)
  const [comment, setComment] = useState("")
  return (
    <Dialog open onOpenChange={(o) => !o && !pending && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Approve {set.name}?</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            if (!pending) onConfirm(comment.trim())
          }}
        >
          <div className="grid gap-1 text-[13px]">
            {data.plainly.map((s) => (
              <span key={s}>{s}</span>
            ))}
            <span className="num text-muted-foreground">
              {time
                ? `It may go live from ${time}.`
                : "It may go live at any time."}
            </span>
          </div>
          <FormTextarea label="Comment" value={comment} onChange={setComment} />
          <div className="mt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={onClose}
              disabled={pending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={pending}>
              {pending ? "Approving…" : "Approve"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
