import { Link } from "@tanstack/react-router"

import type { PlanningCalendarEvent } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { Badge } from "@/components/ui/badge"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

// A planned change on the calendar. Who may see change sets goes to the set;
// for the people it concerns there is this panel, with what they may know
// (docs/features/change-sets.md#who-hears-of-it).

/** Where a change set on the calendar goes: its page, or its panel. */
export function changeLink(e: PlanningCalendarEvent) {
  return (
    e.readable
      ? { to: "/change-sets/$id", params: { id: e.id } }
      : {
          to: "/planning/calendar",
          search: (s: Record<string, unknown>) => ({ ...s, set: e.id }),
        }
  ) as { to: "/change-sets/$id"; params: { id: string } }
}

export function ChangePanel({
  event,
  onClose,
}: {
  event?: PlanningCalendarEvent
  onClose: () => void
}) {
  const f = useDateFormat()
  if (!event) return null
  const { starts_at: from, ends_at: to } = event
  const sameDay = to && f.formatDate(from) === f.formatDate(to)
  const rows = [
    [
      "Planned",
      `${f.formatDateTime(from)}${to ? ` to ${sameDay ? f.formatTime(to) : f.formatDateTime(to)}` : ""}`,
    ],
    [
      "Sites",
      event.sites?.length
        ? event.sites.join(", ")
        : event.shared
          ? "Every site"
          : "",
    ],
    ["Expected impact", event.impact || "Not said"],
  ].filter(([, v]) => v)
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>{event.name}</DialogTitle>
        </DialogHeader>
        <div className="grid gap-3 text-[13px]">
          <span>
            <Badge variant={event.approved ? "success" : "warning"}>
              {event.status_name}
            </Badge>
          </span>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
            {rows.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-muted-foreground">{k}</dt>
                <dd className="whitespace-pre-wrap">{v}</dd>
              </div>
            ))}
          </dl>
          {event.readable && (
            <Link
              to="/change-sets/$id"
              params={{ id: event.id }}
              className="link justify-self-start"
            >
              Open the change set
            </Link>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
