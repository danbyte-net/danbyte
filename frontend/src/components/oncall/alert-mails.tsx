import { useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { MonitoringAlert, OnCallProgress, Paginated } from "@/lib/api"
import { dayIn, useDateFormat } from "@/lib/datetime"
import { alertSearch, mailReasonText } from "@/lib/oncall"
import type { OnCallDelivery } from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import { useUrlInt } from "@/lib/use-url-state"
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
  const [page, setPage] = useState(1)
  return (
    <MailTable
      by="alert"
      id={alertId}
      page={page}
      onPage={setPage}
      bare={bare}
    />
  )
}

/** The Mails tab of a team: all its mails, newest first. */
export function TeamMails({ teamId }: { teamId: string }) {
  // In the URL: Back from an alert returns to the same page.
  const [page, setPage] = useUrlInt("mails_page", 1, { min: 1 })
  return <MailTable by="team" id={teamId} page={page} onPage={setPage} />
}

const mailsQuery = (by: "alert" | "team", id: string, page: number) => ({
  queryKey: onCallKey("deliveries", by, id, String(page)),
  queryFn: () =>
    api<Paginated<OnCallDelivery>>(
      `/api/oncall/deliveries/?${by}=${id}&page=${page}&page_size=${PAGE}`
    ),
  refetchInterval: 60_000,
})

/** How many mails the tab of a team has. */
export function useTeamMailCount(teamId: string) {
  return useQuery(mailsQuery("team", teamId, 1)).data?.count
}

function MailTable({
  by,
  id,
  page,
  onPage,
  bare,
}: {
  by: "alert" | "team"
  id: string
  page: number
  onPage: (page: number) => void
  bare?: boolean
}) {
  const when = useWhen()
  const q = useQuery({
    ...mailsQuery(by, id, page),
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
            header: "Reason",
            cell: (d) => mailReasonText(d.reason),
          },
          by === "team"
            ? {
                id: "about",
                header: "About",
                flex: true,
                className: "min-w-52",
                cell: (d) => <About mail={d} />,
              }
            : {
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
            flex: true,
            className: "min-w-52",
            cell: (d) => (
              <>
                <Badge variant={STATUS[d.status].variant}>
                  {STATUS[d.status].label}
                </Badge>
                {d.error && (
                  <div className="mt-1 text-xs text-muted-foreground">
                    <TruncatedText className="block">{d.error}</TruncatedText>
                  </div>
                )}
              </>
            ),
          },
        ]}
      />
      <Pages count={q.data.count} page={page} onPage={onPage} />
    </div>
  )
}

/** The alert, the reported problem or the root cause of a mail. */
function About({
  mail: { alert, root_cause, problem },
}: {
  mail: OnCallDelivery
}) {
  if (alert)
    return (
      <span className="whitespace-nowrap">
        <Link
          to="/alerts"
          search={alertSearch(alert) as never}
          className="link"
        >
          {alert.title}
        </Link>{" "}
        <span className="font-mono text-muted-foreground">{alert.target}</span>
      </span>
    )
  if (problem)
    return (
      <span className="whitespace-nowrap">
        <Link
          to="/problems/$id"
          params={{ id: problem.id }}
          className="link num"
        >
          {problem.number}
        </Link>{" "}
        <span className="text-muted-foreground">{problem.object}</span>
      </span>
    )
  if (root_cause)
    return (
      <Link
        to="/root-causes/$id"
        params={{ id: root_cause.id }}
        className="link"
      >
        {root_cause.name}
      </Link>
    )
  return dash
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

/** "Next: Carla Rossi at 14:35", or how the mails ended. */
export function OnCallProgressText({
  progress: p,
}: {
  progress: OnCallProgress
}) {
  const { settings, today, formatTime } = useDateFormat()
  const when = useWhen()
  if (p.state !== "waiting")
    return <Badge variant={DONE[p.state].variant}>{DONE[p.state].label}</Badge>
  const at =
    p.next_at &&
    (dayIn(Date.parse(p.next_at), settings.timezone) === today
      ? formatTime(p.next_at)
      : when(p.next_at))
  return (
    <span className="num inline-flex items-center gap-1">
      Next:{" "}
      {p.next_contact ? (
        <OnCallPerson contact={p.next_contact} link={false} />
      ) : (
        "nobody"
      )}
      {at && ` at ${at}`}
    </span>
  )
}

/** The same for an alert in a list. Opens the list of its mails. */
export function AlertProgress({
  alert: a,
  onOpen,
}: {
  alert: MonitoringAlert
  onOpen: () => void
}) {
  const { canDo } = useMe()
  if (!a.oncall) return dash
  const text = <OnCallProgressText progress={a.oncall} />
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
