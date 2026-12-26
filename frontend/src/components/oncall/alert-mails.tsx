import { useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { MonitoringAlert, Paginated } from "@/lib/api"
import { dayIn, useDateFormat } from "@/lib/datetime"
import { mailReasonText } from "@/lib/oncall"
import type { OnCallDelivery } from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { PageButtons } from "@/components/data-table"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"
import { TruncatedText } from "@/components/ui/truncated-text"
import { OnCallPerson } from "./person"
import { onCallKey, useWhen } from "./use-oncall"

/** Rows a page. */
export const PAGE = 25

const STATUS = {
  sending: { label: "Sending", variant: "info" },
  sent: { label: "Sent", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  skipped: { label: "Skipped", variant: "warning" },
} as const satisfies Record<OnCallDelivery["status"], unknown>

/** The mails about one alert to the people on call, newest first. */
export function AlertMails({
  alertId,
  bare,
}: {
  alertId: string
  /** Under an opened row. */
  bare?: boolean
}) {
  const when = useWhen()
  const [page, setPage] = useState(1)
  const q = useQuery({
    queryKey: onCallKey("deliveries", alertId, String(page)),
    queryFn: () =>
      api<Paginated<OnCallDelivery>>(
        `/api/oncall/deliveries/?alert=${alertId}&page=${page}&page_size=${PAGE}`
      ),
    placeholderData: keepPreviousData,
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  return (
    <div className="space-y-2">
      <SimpleTable
        data={q.data.results}
        getRowKey={(d) => d.id}
        bare={bare}
        empty="No mails."
        columns={[
          {
            id: "when",
            header: "When",
            className: "num",
            cell: (d) => when(d.sent_at ?? d.created_at),
          },
          {
            id: "person",
            header: "Person",
            cell: (d) => <OnCallPerson contact={d.contact} />,
          },
          {
            id: "reason",
            header: "As",
            cell: (d) => mailReasonText(d.reason),
          },
          {
            id: "team",
            header: "Team",
            cell: (d) =>
              d.team ? (
                <ColorBadge name={d.team.name} color={d.team.color} />
              ) : (
                dash
              ),
          },
          {
            id: "address",
            header: "Email",
            cell: (d) =>
              d.address ? <span className="font-mono">{d.address}</span> : dash,
          },
          {
            id: "status",
            header: "Status",
            cell: (d) => (
              <Badge variant={STATUS[d.status].variant}>
                {STATUS[d.status].label}
              </Badge>
            ),
          },
          {
            id: "error",
            header: "Problem",
            flex: true,
            className: "min-w-40",
            cell: (d) =>
              d.error ? <TruncatedText>{d.error}</TruncatedText> : dash,
          },
        ]}
      />
      <Pages count={q.data.count} page={page} onPage={setPage} />
    </div>
  )
}

/** Back and forward under a SimpleTable the server pages. */
export function Pages({
  count,
  page,
  onPage,
}: {
  count: number
  page: number
  onPage: (page: number) => void
}) {
  const pages = Math.ceil(count / PAGE)
  if (pages <= 1) return null
  return (
    <div className="flex items-center justify-end gap-2 text-xs whitespace-nowrap text-muted-foreground">
      <PageButtons page={page} pageCount={pages} onPageChange={onPage} />
    </div>
  )
}

const DONE = {
  acknowledged: { label: "Acknowledged", variant: "success" },
  stopped: { label: "Stopped", variant: "secondary" },
  done: { label: "Not acknowledged", variant: "warning" },
} as const

/** "Next: Carla Rossi at 14:35", or how the mails ended. Opens the list. */
export function AlertProgress({
  alert: a,
  onOpen,
}: {
  alert: MonitoringAlert
  onOpen: () => void
}) {
  const { canDo } = useMe()
  const { settings, today, formatTime } = useDateFormat()
  const when = useWhen()
  const p = a.oncall
  if (!p) return dash
  const at =
    p.next_at &&
    (dayIn(Date.parse(p.next_at), settings.timezone) === today
      ? formatTime(p.next_at)
      : when(p.next_at))
  const text =
    p.state === "waiting" ? (
      <span className="num">
        Next: {p.next_contact?.name ?? "nobody"}
        {at && ` at ${at}`}
      </span>
    ) : (
      <Badge variant={DONE[p.state].variant}>{DONE[p.state].label}</Badge>
    )
  if (!canDo("oncallteam", "view")) return text
  return (
    <button
      type="button"
      className="link inline-flex rounded-sm whitespace-nowrap focus-visible:ring-3 focus-visible:ring-ring/50"
      onClick={onOpen}
    >
      {text}
      <span className="sr-only"> - show the mails</span>
    </button>
  )
}

export function AlertMailsDialog({
  alert,
  onClose,
}: {
  alert: MonitoringAlert | null
  onClose: () => void
}) {
  const when = useWhen()
  const by = alert?.acknowledged_by_name
  return (
    <Dialog open={!!alert} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-5xl">
        <DialogHeader>
          <DialogTitle>
            Mails about {alert?.where} {alert?.template?.name ?? alert?.kind}
          </DialogTitle>
          <DialogDescription className={alert?.acknowledged ? "" : "sr-only"}>
            {alert?.acknowledged
              ? `Acknowledged${by ? ` by ${by}` : ""}${alert.acknowledged_at ? `, ${when(alert.acknowledged_at)}` : ""}`
              : "Not acknowledged"}
          </DialogDescription>
        </DialogHeader>
        {alert && <AlertMails alertId={alert.id} />}
      </DialogContent>
    </Dialog>
  )
}
