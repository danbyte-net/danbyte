import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Paginated } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { minutesText } from "@/lib/oncall"
import type { OnCallHistoryAlert, OnCallTeamMini } from "@/lib/oncall"
import { useUrlInt, useUrlPatch, useUrlText } from "@/lib/use-url-state"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { Loading } from "@/components/loading"
import { SeverityBadge } from "@/components/monitoring/severity-badge"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Badge } from "@/components/ui/badge"
import { Combobox } from "@/components/ui/combobox"
import { SimpleTable } from "@/components/ui/simple-table"
import { AlertMails, PAGE, Pages } from "./alert-mails"
import { onCallKey } from "./use-oncall"

const STATES = {
  open: { label: "Open", variant: "destructive" },
  acknowledged: { label: "Acknowledged", variant: "success" },
  resolved: { label: "Resolved", variant: "secondary" },
} as const
type State = keyof typeof STATES
const STATE_TABS: { value: State | ""; label: string }[] = [
  { value: "", label: "All" },
  { value: "open", label: "Open" },
  { value: "acknowledged", label: "Acknowledged" },
  { value: "resolved", label: "Resolved" },
]

/** The Alert history tab: the alerts the people on call got a mail about. The
 * mails open under a row. */
export function OnCallHistory({ teams }: { teams: readonly OnCallTeamMini[] }) {
  const { formatDateTime } = useDateFormat()
  // The same team as on the calendar.
  const [askedTeam] = useUrlText("team")
  const [askedState] = useUrlText("state")
  const [page, setPage] = useUrlInt("page", 1, { min: 1 })
  const patch = useUrlPatch()
  const team = teams.some((t) => t.id === askedTeam) ? askedTeam : ""
  const state = askedState in STATES ? (askedState as State) : ""

  const params = new URLSearchParams({
    page: String(page),
    page_size: String(PAGE),
  })
  if (team) params.set("team", team)
  if (state) params.set("state", state)
  const q = useQuery({
    queryKey: onCallKey("alerts", params.toString()),
    queryFn: () =>
      api<Paginated<OnCallHistoryAlert>>(`/api/oncall/alerts/?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  })

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {teams.length > 1 && (
          <Combobox
            aria-label="Team"
            className="h-8 w-44 shrink-0 text-xs"
            value={team || null}
            onChange={(v) => patch({ team: v ?? undefined, page: undefined })}
            options={teams.map((t) => ({
              value: t.id,
              label: t.name,
              color: t.color,
              badge: true,
            }))}
            noneLabel="All teams"
            placeholder="All teams"
          />
        )}
        <SegmentedTabs
          label="State"
          value={state}
          onValueChange={(v) =>
            patch({ state: v || undefined, page: undefined })
          }
          items={STATE_TABS}
        />
      </div>
      {q.isError ? (
        <QueryError error={q.error} />
      ) : !q.data ? (
        <Loading />
      ) : (
        <>
          <SimpleTable
            data={q.data.results}
            getRowKey={(a) => a.id}
            empty="No alerts."
            renderExpanded={(a) => <AlertMails alertId={a.id} bare />}
            columns={[
              {
                id: "severity",
                header: "Severity",
                cell: (a) => <SeverityBadge severity={a.severity} />,
              },
              {
                id: "alert",
                header: "Alert",
                flex: true,
                className: "min-w-48",
                cell: (a) => a.title,
              },
              {
                id: "target",
                header: "Where",
                cell: (a) => <span className="font-mono">{a.target}</span>,
              },
              {
                id: "teams",
                header: "Teams",
                cell: (a) => (
                  <span className="flex items-center gap-1">
                    {a.teams.map((t) => (
                      <ColorBadge key={t.id} name={t.name} color={t.color} />
                    ))}
                  </span>
                ),
              },
              {
                id: "state",
                header: "State",
                cell: (a) => {
                  const s = STATES[a.state]
                  return <Badge variant={s.variant}>{s.label}</Badge>
                },
              },
              {
                id: "opened",
                header: "Opened",
                className: "num",
                cell: (a) => formatDateTime(a.opened_at),
              },
              {
                id: "by",
                header: "Acknowledged by",
                cell: (a) =>
                  a.acknowledged_by ? (
                    <>
                      {a.acknowledged_by}
                      {a.minutes_to_ack !== null && (
                        <span className="num text-muted-foreground">
                          {" "}
                          after {minutesText(a.minutes_to_ack)}
                        </span>
                      )}
                    </>
                  ) : (
                    dash
                  ),
              },
            ]}
          />
          <Pages count={q.data.count} page={page} onPage={setPage} />
        </>
      )}
    </div>
  )
}
