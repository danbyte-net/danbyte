import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DateTimeSettings } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { formatDateTime, useDateFormat } from "@/lib/datetime"
import { alertsToLines, coverDraft, reasonText, sourceText } from "@/lib/oncall"
import type { OnCallSchedule, OnCallSpan, ShiftDraft } from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import { offsetAt, placeOf } from "@/lib/zones"
import { ColorBadge } from "@/components/cells/color-badge"
import { PhoneLink } from "@/components/cells/phone-link"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { OwnTurnButton } from "./own-turn"
import { OnCallPerson } from "./person"
import { useRefreshOnCall, useWhen } from "./use-oncall"

/** The turn on the clock of the team's zone. */
function teamTime(span: OnCallSpan, s: DateTimeSettings): string {
  return `${formatDateTime(span.start, s)} to ${formatDateTime(span.end, s)}, ${placeOf(s.timezone)}`
}

/** A turn on the calendar: who, when, and where it comes from. */
export function SpanDialog({
  span,
  team,
  onClose,
  onCover,
  onEditShift,
}: {
  span: OnCallSpan | null
  team: OnCallSchedule["teams"][number] | undefined
  onClose: () => void
  onCover: (draft: ShiftDraft) => void
  onEditShift: (id: string) => void
}) {
  const { me, canDo } = useMe()
  const when = useWhen()
  const { settings } = useDateFormat()
  const refresh = useRefreshOnCall()
  const [removing, setRemoving] = useState(false)
  const remove = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/oncall/shifts/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Shift deleted")
      setRemoving(false)
      void refresh()
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  if (!span || !team) return null

  const at = Date.parse(span.start)
  const zone = team.timezone
  const elsewhere =
    !!zone && offsetAt(at, zone) !== offsetAt(at, settings.timezone)
  const gap = span.state === "gap"
  const upcoming = Date.parse(span.end) > Date.now()
  const canChange = canDo("oncallteam", "change")
  const own =
    span.state === "on" && me.id != null && span.contact?.user_id === me.id
  const rows: [string, React.ReactNode][] = [
    ["From", when(span.start)],
    ["Until", when(span.end)],
    [
      "Team's time",
      elsewhere && teamTime(span, { ...settings, timezone: zone }),
    ],
    ["Comes from", sourceText(span)],
    ["Reason", gap && reasonText(span.reason)],
    ["Away", !gap && span.instead_of && span.instead_of.name],
    [
      "Alerts go to",
      gap &&
        !!span.alerts_to?.length &&
        alertsToLines(span.alerts_to, when).map((line) => (
          <div key={line}>{line}</div>
        )),
    ],
    ["Phone", span.contact?.phone && <PhoneLink phone={span.contact.phone} />],
    [
      "Email",
      span.contact?.email && (
        <a href={`mailto:${span.contact.email}`} className="link font-mono">
          {span.contact.email}
        </a>
      ),
    ],
  ]
  return (
    <>
      <Dialog open onOpenChange={(o) => !o && onClose()}>
        <DialogContent size="md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 pr-8">
              <ColorBadge name={team.name} color={team.color} />
              {gap && <Badge variant="destructive">Nobody</Badge>}
              {span.contact && <OnCallPerson contact={span.contact} />}
            </DialogTitle>
          </DialogHeader>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[13px]">
            {rows
              .filter(([, v]) => v)
              .map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="whitespace-nowrap text-muted-foreground">
                    {k}
                  </dt>
                  <dd className="num">{v}</dd>
                </div>
              ))}
          </dl>
          {upcoming && (canChange || own) && (
            <DialogFooter>
              {own && (
                <OwnTurnButton
                  team={team}
                  at={
                    Date.parse(span.start) > Date.now() ? span.start : undefined
                  }
                  canStepAway={!!team.self_away}
                  size="sm"
                  onSaved={onClose}
                />
              )}
              {canChange && span.shift_id && (
                <>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-destructive hover:text-destructive"
                    writes="DELETE /api/oncall/shifts/{}/"
                    onClick={() => setRemoving(true)}
                  >
                    Delete shift
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    writes="PATCH /api/oncall/shifts/{}/"
                    onClick={() => onEditShift(span.shift_id!)}
                  >
                    Edit shift
                  </Button>
                </>
              )}
              {canChange && (
                <Button
                  size="sm"
                  writes="POST /api/oncall/shifts/"
                  onClick={() => onCover(coverDraft(span, Date.now()))}
                >
                  Cover this turn
                </Button>
              )}
            </DialogFooter>
          )}
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title="Delete this shift?"
        pending={remove.isPending}
        writes="DELETE /api/oncall/shifts/{}/"
        onConfirm={() => span.shift_id && remove.mutate(span.shift_id)}
      />
    </>
  )
}
