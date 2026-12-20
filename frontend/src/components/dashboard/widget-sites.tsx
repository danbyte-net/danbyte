import type { ReactNode } from "react"
import { Link } from "@tanstack/react-router"

import type { RiskLevel, SiteOverview, SiteOverviewRow } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import {
  RISK_LABELS,
  RISK_LEVELS,
  overviewLink,
  overviewPageSearch,
  reasonLink,
  reasonText,
} from "@/lib/site-overview"
import { overviewScope, useSitesOverview } from "@/lib/use-sites-overview"
import { useMe } from "@/lib/use-me"
import { CapacityBar } from "@/components/cells/capacity-bar"
import { dash } from "@/components/cells/dash"
import {
  ArrivingCell,
  OverviewAnchor,
  RISK_VARIANT,
  RiskCell,
} from "@/components/columns/site-overview-columns"
import { Loading } from "@/components/loading"
import { PlannedStatusNotice } from "@/components/planned-status-notice"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"

// The sites widgets: the Sites overview (docs/features/site-overview.md) on a
// dashboard. All of them read one request (`useSitesOverview`), which holds
// only what the viewer may see; they follow a board's site and region scope.

/** Rows a widget lists before it points at the Sites page. */
const MAX_ROWS = 10

function Muted({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-full min-h-[80px] items-center justify-center text-sm text-muted-foreground">
      {children}
    </div>
  )
}

/** The overview for a board's scope, with the states every sites widget
 * shares. */
function Overview({
  scope,
  children,
}: {
  scope?: string
  children: (data: SiteOverview) => ReactNode
}) {
  const { canDo, isLoading } = useMe()
  const allowed = canDo("site", "view")
  const q = useSitesOverview(scope, { enabled: allowed, staleTime: 60_000 })
  if (isLoading || q.isLoading) return <Loading className="min-h-[80px]" />
  if (!allowed) return <Muted>No access</Muted>
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return null
  if (!q.data.results.length) return <Muted>No sites.</Muted>
  return children(q.data)
}

/** Sites → Overview, at these levels and within the board's scope. */
function OverviewPageLink({
  data,
  scope,
  levels,
  className = "link",
  children,
}: {
  data: SiteOverview
  scope?: string
  levels?: RiskLevel[]
  className?: string
  children: ReactNode
}) {
  return (
    <Link
      to="/sites"
      search={
        overviewPageSearch(
          data.results,
          overviewScope(scope),
          levels ?? []
        ) as never
      }
      className={className}
    >
      {children}
    </Link>
  )
}

function Footer({ children }: { children: ReactNode }) {
  return <div className="mt-2 text-xs whitespace-nowrap">{children}</div>
}

const siteColumn: SimpleColumn<SiteOverviewRow> = {
  id: "site",
  header: "Site",
  cell: (r) => (
    <Link to="/sites/$id" params={{ id: r.id }} className="link font-medium">
      {r.name}
    </Link>
  ),
}

export function SitesRiskWidget({ scope }: { scope?: string }) {
  return (
    <Overview scope={scope}>
      {(data) => (
        <div className="grid h-full min-h-40 grid-cols-2 gap-2">
          {RISK_LEVELS.map((level) => {
            const n = data.results.filter((r) => r.risk.level === level).length
            return (
              <OverviewPageLink
                key={level}
                data={data}
                scope={scope}
                levels={[level]}
                className="flex flex-col items-start justify-center gap-1.5 rounded-md border border-border p-2.5 hover:bg-muted/40"
              >
                <span
                  className={`num text-2xl font-semibold tabular-nums ${n ? "" : "text-muted-foreground"}`}
                >
                  {n.toLocaleString()}
                </span>
                <Badge variant={RISK_VARIANT[level]}>
                  {RISK_LABELS[level]}
                </Badge>
              </OverviewPageLink>
            )
          })}
        </div>
      )}
    </Overview>
  )
}

/** The worst two reasons in the row; the pill lists them all. */
function Reasons({ row, data }: { row: SiteOverviewRow; data: SiteOverview }) {
  const { reasons } = row.risk
  return (
    <span className="inline-flex items-center gap-3 whitespace-nowrap">
      {reasons.slice(0, 2).map((r) => {
        const to = reasonLink(row, r, data)
        const text = reasonText(r)
        return to ? (
          <OverviewAnchor key={r.code} to={to}>
            {text}
          </OverviewAnchor>
        ) : (
          <span key={r.code}>{text}</span>
        )
      })}
      {reasons.length > 2 && (
        <span className="text-muted-foreground">+{reasons.length - 2}</span>
      )}
    </span>
  )
}

const WORST: RiskLevel[] = ["high", "medium"]

export function SitesAttentionWidget({ scope }: { scope?: string }) {
  return (
    <Overview scope={scope}>
      {(data) => {
        // As the server sorts them: the worst first.
        const rows = data.results.filter((r) => WORST.includes(r.risk.level))
        if (!rows.length) return <Muted>No site at High or Medium.</Muted>
        return (
          <>
            <SimpleTable
              columns={[
                siteColumn,
                {
                  id: "risk",
                  header: "Risk",
                  cell: (r) => <RiskCell row={r} data={data} />,
                },
                {
                  id: "reasons",
                  header: "Reasons",
                  flex: true,
                  cell: (r) => <Reasons row={r} data={data} />,
                },
              ]}
              data={rows.slice(0, MAX_ROWS)}
              getRowKey={(r) => r.id}
            />
            {rows.length > MAX_ROWS && (
              <Footer>
                <OverviewPageLink data={data} scope={scope} levels={WORST}>
                  All {rows.length.toLocaleString()}
                </OverviewPageLink>
              </Footer>
            )}
          </>
        )
      }}
    </Overview>
  )
}

/** What is on its way, per site: the date that passed longest ago first, then
 * the one due soonest, then those without a date. */
export function arrivingRows(rows: SiteOverviewRow[]): SiteOverviewRow[] {
  const late = (r: SiteOverviewRow) =>
    r.arriving.late_devices + r.arriving.late_parts > 0 ? 0 : 1
  const day = (r: SiteOverviewRow) => r.arriving.first_expected_on ?? "9999"
  return rows
    .filter((r) => r.arriving.devices || r.arriving.parts)
    .sort(
      (a, b) =>
        late(a) - late(b) ||
        day(a).localeCompare(day(b)) ||
        a.name.localeCompare(b.name)
    )
}

export function SitesArrivingWidget({ scope }: { scope?: string }) {
  const { canDo } = useMe()
  const { formatDate } = useDateFormat()
  return (
    <Overview scope={scope}>
      {(data) => {
        if (
          !["device", "inventoryitem", "module"].some((t) => canDo(t, "view"))
        )
          return <Muted>No access</Muted>
        const rows = arrivingRows(data.results)
        return (
          <>
            {!data.planned_devices_marked && (
              <PlannedStatusNotice className="mb-2" />
            )}
            {rows.length ? (
              <SimpleTable
                columns={[
                  siteColumn,
                  {
                    id: "expected",
                    header: "Expected",
                    cell: (r) =>
                      r.arriving.first_expected_on ? (
                        <span className="num">
                          {formatDate(r.arriving.first_expected_on)}
                        </span>
                      ) : (
                        dash
                      ),
                  },
                  {
                    id: "arriving",
                    header: "Arriving",
                    flex: true,
                    cell: (r) => <ArrivingCell row={r} />,
                  },
                ]}
                data={rows.slice(0, MAX_ROWS)}
                getRowKey={(r) => r.id}
              />
            ) : (
              <Muted>Nothing on its way.</Muted>
            )}
            {rows.length > MAX_ROWS && (
              <Footer>
                <OverviewPageLink data={data} scope={scope}>
                  All sites
                </OverviewPageLink>
              </Footer>
            )}
          </>
        )
      }}
    </Overview>
  )
}

export function SitesFullestWidget({ scope }: { scope?: string }) {
  return (
    <Overview scope={scope}>
      {(data) => {
        if (data.results.every((r) => !r.capacity))
          return <Muted>No access</Muted>
        const rows = data.results
          .flatMap((r) =>
            r.capacity?.pct == null ? [] : [{ r, pct: r.capacity.pct }]
          )
          .sort((a, b) => b.pct - a.pct || a.r.name.localeCompare(b.r.name))
        if (!rows.length) return <Muted>No racks.</Muted>
        return (
          <>
            <SimpleTable
              columns={[
                {
                  id: "site",
                  header: "Site",
                  flex: true,
                  cell: ({ r }) => (
                    <Link
                      to="/sites/$id"
                      params={{ id: r.id }}
                      search={{ tab: "capacity" } as never}
                      className="link font-medium"
                    >
                      {r.name}
                    </Link>
                  ),
                },
                {
                  id: "capacity",
                  header: "Capacity",
                  cell: ({ r, pct }) => {
                    const to = overviewLink(r, "capacity", data)
                    const text = `${Math.round(pct)}%`
                    return (
                      <span className="inline-flex items-center gap-2">
                        <CapacityBar ratio={pct / 100} className="w-24" />
                        {to ? (
                          <OverviewAnchor to={to} className="num link">
                            {text}
                          </OverviewAnchor>
                        ) : (
                          <span className="num">{text}</span>
                        )}
                      </span>
                    )
                  },
                },
              ]}
              data={rows.slice(0, MAX_ROWS)}
              getRowKey={({ r }) => r.id}
            />
            {rows.length > MAX_ROWS && (
              <Footer>
                <OverviewPageLink data={data} scope={scope}>
                  All sites
                </OverviewPageLink>
              </Footer>
            )}
          </>
        )
      }}
    </Overview>
  )
}
