import { useMemo, useState } from "react"
import { Link, useNavigate, useSearch } from "@tanstack/react-router"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { ListFilter, RefreshCw, Search } from "lucide-react"

import { api } from "@/lib/api"
import type {
  ComplianceConnectionResults,
  ComplianceRule,
  ConnectionState,
} from "@/lib/api"
import { saysNotInstalled } from "@/lib/filter-expr"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { connectionResultColumns } from "@/components/columns/compliance-columns"

import { OBJECT_TYPE_LABEL, OneUserNote } from "./compliance-shared"
import { useConnectionRun } from "./connection-run"

const PAGE = 50
const EMPTY: Record<ConnectionState, string> = {
  failed: "Nothing fails this rule.",
  unknown: "Nothing is unknown.",
  passed: "Nothing passes yet.",
}
/** How often the page looks again while objects wait to be checked. */
const WAIT = 3000

/** The Results tab of an uplink, power or single-point-of-failure rule: what
 * the last run found, failed, unknown and passed kept apart. */
export function ConnectionResults({
  rule: r,
  notChecked,
  hosts = false,
  config = false,
}: {
  rule: ComplianceRule
  notChecked?: string | null
  /** The rule asks what hosts have: judged now, for one object type at a time. */
  hosts?: boolean
  /** The rule is on configurations: one object type at a time too. */
  config?: boolean
}) {
  const types = r.object_types.length ? r.object_types : [r.object_type]
  const [type, setType] = useState(types[0])
  const search: { state?: unknown } = useSearch({ strict: false })
  const nav = useNavigate()
  const state: ConnectionState =
    search.state === "unknown" || search.state === "passed"
      ? search.state
      : "failed"
  const [page, setPage] = useState(1)
  const [find, setFind] = useState("")
  const { run, checking, start } = useConnectionRun()
  const params = new URLSearchParams({
    state,
    page: String(page),
    page_size: String(PAGE),
    search: find.trim(),
    ...(hosts || config ? { object_type: type } : {}),
  }).toString()
  const q = useQuery({
    queryKey: ["compliance-rule-results", r.id, params],
    queryFn: () =>
      api<ComplianceConnectionResults>(
        `/api/compliance-rules/${r.id}/results/?${params}`
      ),
    placeholderData: keepPreviousData,
    refetchInterval: (query) =>
      config && query.state.data?.waiting ? WAIT : false,
  })
  const columns = useMemo(() => connectionResultColumns({ config }), [config])
  const counts = q.data?.counts

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <SegmentedTabs<ConnectionState>
          value={state}
          onValueChange={(v) => {
            setPage(1)
            void nav({
              to: "/compliance-rules/$id",
              params: { id: r.id },
              search: { tab: "results", state: v } as never,
              replace: true,
            })
          }}
          items={[
            { value: "failed", label: "Failed", count: counts?.failed },
            {
              value: "unknown",
              label: hosts ? "Not checked" : config ? "Not known" : "Unknown",
              count: counts?.unknown,
            },
            { value: "passed", label: "Passed", count: counts?.passed },
          ]}
        />
        {(hosts || config) && types.length > 1 && (
          <SegmentedTabs
            value={type}
            onValueChange={(v) => {
              setPage(1)
              setType(v)
            }}
            items={types.map((t) => ({
              value: t,
              label: OBJECT_TYPE_LABEL[t] ?? t,
            }))}
          />
        )}
        <div className="relative w-56">
          <Search className="absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={find}
            onChange={(e) => {
              setPage(1)
              setFind(e.target.value)
            }}
            placeholder="Search objects…"
            aria-label="Search objects"
            className="h-8 pl-8 text-xs"
          />
        </div>
        <div className="ml-auto flex items-center gap-2">
          {config && !!q.data?.waiting && (
            <span className="text-xs whitespace-nowrap text-muted-foreground">
              {q.data.waiting.toLocaleString()} waiting
            </span>
          )}
          {!config && run?.status === "failed" && (
            <Badge variant="destructive">{run.error}</Badge>
          )}
          {!!counts?.failed && (
            <Button size="sm" variant="outline" asChild>
              <Link to="/compliance" search={{ tab: "violations", rule: r.id }}>
                <ListFilter className="h-3.5 w-3.5" />
                Triage
              </Link>
            </Button>
          )}
          {!hosts && (
            <Button
              writes="POST /api/compliance/run/"
              size="sm"
              variant="outline"
              onClick={() =>
                start(() => {
                  if (config) void q.refetch()
                })
              }
              disabled={checking || !r.enabled}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              {checking ? "Checking…" : "Check now"}
            </Button>
          )}
        </div>
      </div>
      {hosts &&
        (saysNotInstalled(r.condition) || saysNotInstalled(r.scope)) && (
          <OneUserNote className="mb-3" />
        )}
      {q.isError ? (
        <QueryError error={q.error} />
      ) : !q.data ? (
        <Loading />
      ) : q.data.count === 0 ? (
        <EmptyState
          title={
            !r.enabled
              ? "This rule is disabled."
              : notChecked ||
                (find.trim()
                  ? "No objects match."
                  : hosts && state === "unknown"
                    ? "Every host was read."
                    : config && state === "unknown"
                      ? "Every configuration was read."
                      : EMPTY[state])
          }
        />
      ) : (
        <DataTable
          data={q.data.results}
          columns={columns}
          flexColumn="result"
          embedded
          serverPagination={{
            page,
            pageCount: Math.ceil(q.data.count / PAGE),
            totalRows: q.data.count,
            onPageChange: setPage,
          }}
        />
      )}
    </div>
  )
}
