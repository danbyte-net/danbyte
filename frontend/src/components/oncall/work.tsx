import { useMemo } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { Paginated } from "@/lib/api"
import { ONLY_ME } from "@/lib/oncall"
import type { OnCallWork, OnCallWorkAlert } from "@/lib/oncall"
import type { Problem } from "@/lib/problems"
import { useUrlInt, useUrlPatch, useUrlText } from "@/lib/use-url-state"
import { buildWorkAlertColumns } from "@/components/columns/alert-columns"
import { buildProblemColumns } from "@/components/columns/problem-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { useProblems } from "@/components/problems/use-problems"
import { QueryError } from "@/components/query-error"
import { Combobox } from "@/components/ui/combobox"
import { Section } from "@/components/ui/section"
import { onCallKey, useOnCallWork } from "./use-oncall"

const PAGE = 25
const HIDDEN = { reports: false, site: false, kind: false }

/** How much there is on the tab. Nothing instead of 0. */
export const workCount = (work: OnCallWork | undefined) =>
  (work && work.problems + work.alerts) || undefined

/** The work of the team in the address, which the schedule has too: an id,
 * "all", or empty for the reader's own teams. One they may not see, or that is
 * gone, is as if there were none. */
export function useWork() {
  const [inUrl] = useUrlText("team")
  // The schedule's "Only me" is the reader's own teams here.
  const asked = inUrl === ONLY_ME ? "" : inUrl
  const q = useOnCallWork(asked)
  const gone =
    asked !== "" &&
    asked !== "all" &&
    (q.isError || q.data?.teams.some((t) => t.id === asked) === false)
  const team = gone ? "" : asked
  const { data, isLoading } = useOnCallWork(team)
  return { team, data, isLoading: q.isLoading || isLoading }
}

/** Which teams to show. Not there with one team. */
export function WorkTeamFilter({
  work,
  team,
}: {
  work: OnCallWork | undefined
  team: string
}) {
  const patch = useUrlPatch()
  const teams = work?.teams ?? []
  if (teams.length < 2) return null
  const own = teams.some((t) => t.mine)
  const first = own ? "My teams" : "All teams"
  return (
    <Combobox
      aria-label="Team"
      className="h-8 w-44 shrink-0 text-xs"
      value={(team !== "all" || own) && team ? team : null}
      onChange={(v) =>
        patch({
          team: v ?? undefined,
          problems_page: undefined,
          alerts_page: undefined,
        })
      }
      options={[
        ...(own ? [{ value: "all", label: "All teams" }] : []),
        ...teams.map((t) => ({
          value: t.id,
          label: t.name,
          color: t.color,
          badge: true,
        })),
      ]}
      noneLabel={first}
      placeholder={first}
    />
  )
}

/** What is open for on-call teams: what users reported, and the alerts. */
export function OnCallWorkView({
  work,
  team,
  single = false,
}: {
  work: OnCallWork
  /** As in the address. */
  team: string
  /** On the page of that team: its name isn't said again. */
  single?: boolean
}) {
  const own = work.teams.filter((t) => t.mine).map((t) => t.id)
  const ids = team === "all" ? [] : team ? [team] : own
  const { problems, alerts } = work.sees
  if (work.problems + work.alerts === 0)
    return <EmptyState title="No open work." />
  return (
    <div className="space-y-6">
      {problems && <OpenProblems teams={ids} single={single} />}
      {alerts && <OpenAlerts team={team} single={single} />}
    </div>
  )
}

function OpenProblems({ teams, single }: { teams: string[]; single: boolean }) {
  const nav = useNavigate()
  const [page, setPage] = useUrlInt("problems_page", 1, { min: 1 })
  const params = new URLSearchParams({
    status: "open",
    // New before taken.
    ordering: "status,created_at",
    page: String(page),
    page_size: String(PAGE),
  })
  if (teams.length) params.set("team", teams.join(","))
  const q = useProblems(params.toString(), true, 30_000)
  // No column of buttons without a button in it.
  const take = !!q.data?.results.some((p) => p.status === "new" && p.can?.take)
  const columns = useMemo(
    () =>
      buildProblemColumns({ take }).filter((c) => !single || c.id !== "team"),
    [single, take]
  )
  return (
    <WorkTable<Problem>
      title="Open problems"
      empty="No open problems."
      tableId="oncall-problems"
      columns={columns}
      flexColumn="text"
      hidden={HIDDEN}
      query={q}
      page={page}
      onPage={setPage}
      onRowClick={(p) =>
        void nav({ to: "/problems/$id", params: { id: p.id } })
      }
    />
  )
}

function OpenAlerts({ team, single }: { team: string; single: boolean }) {
  const [page, setPage] = useUrlInt("alerts_page", 1, { min: 1 })
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(PAGE),
  })
  if (team) params.set("team", team)
  const q = useQuery({
    queryKey: onCallKey("work", "alerts", params.toString()),
    queryFn: () =>
      api<Paginated<OnCallWorkAlert>>(`/api/oncall/work/alerts/?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  })
  const columns = useMemo(
    () => buildWorkAlertColumns().filter((c) => !single || c.id !== "team"),
    [single]
  )
  return (
    <WorkTable<OnCallWorkAlert>
      title="Open alerts"
      empty="No open alerts."
      tableId="oncall-alerts"
      columns={columns}
      flexColumn="check"
      query={q}
      page={page}
      onPage={setPage}
    />
  )
}

function WorkTable<T extends { id: string }>({
  title,
  empty,
  query: q,
  page,
  onPage,
  hidden,
  ...table
}: {
  title: string
  empty: string
  query: {
    data?: Paginated<T>
    isError: boolean
    error: unknown
    isPlaceholderData: boolean
  }
  page: number
  onPage: (page: number) => void
  hidden?: Record<string, boolean>
} & Pick<
  React.ComponentProps<typeof DataTable<T>>,
  "tableId" | "columns" | "flexColumn" | "onRowClick"
>) {
  const total = q.data?.count
  const pages = Math.max(1, Math.ceil((total ?? 0) / PAGE))
  return (
    <Section title={title} count={total || undefined}>
      {q.isError ? (
        <QueryError error={q.error} />
      ) : !q.data ? (
        <Loading />
      ) : total === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <DataTable
          {...table}
          data={q.data.results}
          initialColumnVisibility={hidden}
          embedded
          refreshing={q.isPlaceholderData}
          serverPagination={{
            page,
            pageCount: pages,
            totalRows: total ?? 0,
            onPageChange: onPage,
          }}
        />
      )}
    </Section>
  )
}
