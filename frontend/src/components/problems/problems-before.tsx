import { useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import {
  Link,
  useNavigate,
  useRouterState,
  useSearch,
} from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { Paginated } from "@/lib/api"
import { objectForPath } from "@/lib/object-routes"
import { BEFORE_KINDS, NAMED_AS } from "@/lib/problem-parts"
import type { ProblemBefore } from "@/lib/problem-parts"
import { isOpen } from "@/lib/problems"
import { dash } from "@/components/cells/dash"
import { Loading } from "@/components/loading"
import { PAGE, Pages } from "@/components/oncall/alert-mails"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Combobox } from "@/components/ui/combobox"
import { SimpleTable } from "@/components/ui/simple-table"
import { ProblemObjectLink, ProblemStatusBadge } from "./badges"
import { PartLink, hiddenText } from "./part-link"
import { problemKey, useMoment, useProblemAccess } from "./use-problems"

interface Before extends Paginated<ProblemBefore> {
  versions: { version: string; count: number }[]
}

interface Target {
  kind: string
  id: string
}

function useBefore(target: Target | null, page = 1, version = "") {
  return useQuery({
    queryKey: problemKey(
      "before",
      target?.kind ?? "",
      target?.id ?? "",
      version,
      String(page)
    ),
    queryFn: () =>
      api<Before>(
        `/api/problems/before/?${new URLSearchParams({
          object_type: target!.kind,
          object_id: target!.id,
          page: String(page),
          page_size: String(PAGE),
          ...(version && { version }),
        })}`
      ),
    enabled: !!target,
    staleTime: 60_000,
    retry: false,
    placeholderData: keepPreviousData,
  })
}

/** The tab DetailShell adds. */
export const BEFORE_TAB = "problems-before"

/** The problems the page's object had before, for who works on problems. The
 * tab is only there when there is one. Wired by route, like Planning. */
export function useProblemsBefore(
  tab: string,
  onTabChange: (v: string) => void
) {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const search = useSearch({ strict: false })
  const navigate = useNavigate()
  const page = objectForPath(pathname)
  const kind = page && BEFORE_KINDS[page.objectType]
  const works = useProblemAccess().data?.problems === true
  const target = kind && works ? { kind, id: page.id } : null
  const { data } = useBefore(target)
  const rows = data?.results ?? []
  if (!target || !data?.count)
    return { target: null, count: 0, line: null, tab, onTabChange }
  const suspected = rows.filter(
    (r) => r.named_as === "suspected" && isOpen(r.status)
  )
  return {
    target,
    count: data.count,
    line: suspected.length > 0 && (
      <p className="shrink-0 border-b border-border px-6 py-2 text-[13px]">
        <span className="text-muted-foreground">Suspected in </span>
        {suspected.slice(0, 3).map((r, i) => (
          <span key={r.id}>
            {i > 0 && ", "}
            <Link
              to="/monitoring/problems/$id"
              params={{ id: r.id }}
              className="link num"
            >
              {r.number}
            </Link>{" "}
            {r.object.name}
          </span>
        ))}
        {suspected.length > 3 && ` and ${suspected.length - 3} more`}
      </p>
    ),
    tab: search.tab === BEFORE_TAB ? BEFORE_TAB : tab,
    onTabChange: (v: string) => {
      if (v !== BEFORE_TAB) return onTabChange(v)
      void navigate({
        to: ".",
        search: (prev: Record<string, unknown>) => ({
          ...prev,
          tab: BEFORE_TAB,
        }),
      })
    },
  }
}

export function ProblemsBefore({ target }: { target: Target }) {
  const [page, setPage] = useState(1)
  const [version, setVersion] = useState<string | null>(null)
  const q = useBefore(target, page, version ?? "")
  const moment = useMoment()
  if (q.isLoading) return <Loading />
  if (!q.data) return <QueryError error={q.error} />
  const versions = q.data.versions
  return (
    <div className="space-y-3">
      {versions.length > 0 && (
        <Combobox
          aria-label="Version"
          className="w-64"
          value={version}
          onChange={(v) => {
            setVersion(v)
            setPage(1)
          }}
          options={versions.map((v) => ({
            value: v.version,
            label: v.version,
            hint: String(v.count),
          }))}
          noneLabel="All versions"
          placeholder="All versions"
        />
      )}
      <SimpleTable
        data={q.data.results}
        getRowKey={(r) => r.id}
        empty="No problems."
        columns={[
          {
            id: "number",
            header: "Number",
            cell: (r) => (
              <Link
                to="/monitoring/problems/$id"
                params={{ id: r.id }}
                className="link num font-medium"
              >
                {r.number}
              </Link>
            ),
          },
          {
            id: "at",
            header: "Reported",
            className: "num",
            cell: (r) => moment(r.created_at),
          },
          {
            id: "status",
            header: "Status",
            cell: (r) => <ProblemStatusBadge status={r.status} />,
          },
          {
            id: "object",
            header: "Object",
            cell: (r) => <ProblemObjectLink object={r.object} />,
          },
          {
            id: "as",
            header: "This was",
            cell: (r) => {
              const as = NAMED_AS[r.named_as]
              return <Badge variant={as.variant}>{as.label}</Badge>
            },
          },
          ...(versions.length > 0
            ? [
                {
                  id: "version",
                  header: "Version",
                  className: "num",
                  cell: (r: ProblemBefore) => r.versions.join(", ") || dash,
                },
              ]
            : []),
          {
            id: "fault",
            header: "At fault",
            cellClassName: "whitespace-normal min-w-40",
            cell: (r) =>
              r.at_fault.length || r.at_fault_hidden ? (
                <>
                  {r.at_fault.map((p, i) => (
                    <span key={p.id}>
                      {i > 0 && ", "}
                      <PartLink part={p} />
                    </span>
                  ))}
                  {r.at_fault_hidden > 0 && (
                    <span className="text-muted-foreground">
                      {r.at_fault.length > 0 && ", "}
                      {hiddenText(r.at_fault_hidden)}
                    </span>
                  )}
                </>
              ) : (
                dash
              ),
          },
          {
            id: "solved",
            header: "What it was",
            flex: true,
            className: "min-w-48",
            cellClassName: "whitespace-normal",
            cell: (r) => r.solved_text || dash,
          },
        ]}
      />
      <Pages count={q.data.count} page={page} onPage={setPage} />
    </div>
  )
}
