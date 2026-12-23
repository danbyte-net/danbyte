import { Fragment } from "react"
import { Link } from "@tanstack/react-router"

import { toSetting } from "@/lib/settings-catalog"
import type { PersonPage } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { changesText, lastSeenText } from "@/lib/person-times"
import { useWaitingSets } from "@/lib/change-set-waiting"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { KvCard, dash, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { PhoneLink } from "@/components/cells/phone-link"

/** Who this is, how and when to reach them, and what is open for them. */
export function PersonOverviewTab({ person }: { person: PersonPage }) {
  const waiting = useWaitingSets()
  const open = openRows(person, waiting)
  const sets = changeSetRows(person)
  return (
    <div className="grid items-start gap-6 lg:grid-cols-2">
      <KvCard title="Contact" rows={useContactRows(person)} />
      <div className="grid gap-6">
        {open.length > 0 && <KvCard title="Open now" rows={open} />}
        {sets.length > 0 && <KvCard title="Change sets" rows={sets} />}
      </div>
    </div>
  )
}

function useContactRows(p: PersonPage): KvRow[] {
  const f = useDateFormat()
  const changes = p.hours ? changesText(p.hours, f.settings) : ""
  return [
    { label: "Username", value: mono(p.username), copy: p.username },
    ...(p.email
      ? [
          {
            label: "Email",
            value: (
              <a href={`mailto:${p.email}`} className="link">
                {p.email}
              </a>
            ),
            copy: p.email,
          },
        ]
      : []),
    ...(p.contact?.phone
      ? [{ label: "Phone", value: <PhoneLink phone={p.contact.phone} /> }]
      : []),
    ...(p.contact
      ? [
          {
            label: "Contact page",
            value: (
              <Link
                to="/contacts/$id"
                params={{ id: p.contact.id }}
                className="link"
              >
                {p.contact.name}
              </Link>
            ),
          },
        ]
      : []),
    {
      label: "Working hours",
      value: p.hours ? (
        <span className="grid gap-1">
          <span>{p.hours.display}</span>
          <span className="flex items-center gap-2 empty:hidden">
            {p.hours.open && <Badge variant="success">Available now</Badge>}
            {changes && (
              <span className="text-muted-foreground">{changes}</span>
            )}
          </span>
        </span>
      ) : p.is_you ? (
        <Link {...toSetting("prefs.working-hours")} className="link">
          State yours
        </Link>
      ) : (
        dash
      ),
    },
    ...(p.last_seen_shown
      ? [
          {
            label: "Last seen",
            value: p.last_seen ? (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span>{lastSeenText(p.last_seen, f.settings)}</span>
                </TooltipTrigger>
                <TooltipContent>{f.formatDateTime(p.last_seen)}</TooltipContent>
              </Tooltip>
            ) : (
              dash
            ),
          },
        ]
      : []),
    { label: "Sites", value: <Sites sites={p.sites} /> },
  ]
}

function Sites({ sites }: { sites: PersonPage["sites"] }) {
  if (!sites) return dash
  if (sites.all) return <>All sites</>
  return (
    <>
      {sites.sites.map((s, i) => (
        <Fragment key={s.id}>
          {i > 0 && ", "}
          <Link to="/sites/$id" params={{ id: s.id }} className="link">
            {s.name}
          </Link>
        </Fragment>
      ))}
    </>
  )
}

const WORK = [
  { kind: "task", label: "Tasks" },
  { kind: "change", label: "Planned changes" },
  { kind: "delivery", label: "Deliveries" },
] as const

function openRows(
  p: PersonPage,
  waiting: { count: number; approves: boolean }
): KvRow[] {
  const id = String(p.id)
  return [
    // Only yours: whose approval a set waits for says what they may do.
    ...(p.is_you && waiting.approves
      ? [
          {
            label: "Waiting for you",
            value: waiting.count ? (
              <Link
                to="/change-sets"
                search={{ view: "waiting" } as never}
                className="link num"
              >
                {waiting.count} change set{waiting.count === 1 ? "" : "s"}
              </Link>
            ) : (
              dash
            ),
          },
        ]
      : []),
    ...WORK.flatMap(({ kind, label }) => {
      const n = p.work[kind]
      if (!n) return []
      return [
        {
          label,
          value: n.count ? (
            <span className="inline-flex items-center gap-2">
              <Link
                to="/people/$id"
                params={{ id }}
                search={{ tab: "work", kind } as never}
                className="link num"
              >
                {n.count}
              </Link>
              {n.late > 0 && <Badge variant="destructive">{n.late} late</Badge>}
            </span>
          ) : (
            dash
          ),
        },
      ]
    }),
  ]
}

function changeSetRows(p: PersonPage): KvRow[] {
  const n = p.change_sets
  if (!n) return []
  const rows: [string, number, Record<string, string>, boolean?][] = [
    ["Open", n.open, { state: "open" }, true],
    ["Waiting for approval", n.submitted, { state: "submitted" }, true],
    ["Approved", n.approved, { state: "approved" }],
    ["Merged", n.merged, { state: "merged" }, true],
    ["Undone", n.undone, { state: "undone" }],
    ["Closed", n.closed, { state: "closed" }],
    ["Sent back", n.sent_back, { went: "sent-back" }],
    ["Without approval", n.unapproved, { went: "unapproved" }],
    ["Approved for others", n.approved_by_them, { by: "approver" }],
  ]
  return rows
    .filter(([, count, , always]) => count > 0 || always)
    .map(([label, count, search]) => ({
      label,
      value: count ? (
        <Link
          to="/people/$id"
          params={{ id: String(p.id) }}
          search={{ tab: "change-sets", ...search } as never}
          className="link num"
        >
          {count}
        </Link>
      ) : (
        dash
      ),
    }))
}
