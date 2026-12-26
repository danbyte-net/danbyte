import { useEffect, useMemo, useState } from "react"
import { useSearch } from "@tanstack/react-router"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import type { SortingState } from "@tanstack/react-table"
import { X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { CheckListResponse, CheckListRow, CheckStatus } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useUrlPatch } from "@/lib/use-url-state"
import { Button } from "@/components/ui/button"
import { DataTable, selectionColumn } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Switch } from "@/components/ui/switch"
import type { FilterSnapshot } from "@/components/table-filters"
import {
  CHECK_ORDERING,
  checkColumns,
} from "@/components/columns/check-columns"
import type { CheckColumnId } from "@/components/columns/check-columns"
import { MonitoringRail, RAIL_KEYS, railActiveCount } from "./monitoring-rail"
import type { RailFilters } from "./monitoring-rail"
import { useMonitoringCrumb } from "./monitoring-tabs"

// Quick-filter tabs: "all" first, then the states an operator scans for
// most. One click sets the whole status filter; the rail's Status facet
// combines several.
const TABS: { value: CheckStatus | "all"; label: string }[] = [
  { value: "all", label: "All" },
  { value: "up", label: "Up" },
  { value: "degraded", label: "Degraded" },
  { value: "down", label: "Down" },
  { value: "stale", label: "Stale" },
  { value: "skipped", label: "Skipped" },
  { value: "unknown", label: "Unknown" },
]

const PAGE = 50
const str = (v: unknown): string | undefined =>
  typeof v === "string" && v !== "" ? v : undefined

/** `ordering` param ↔ the table's sort state, so a `SortHeader` click asks
 * the server for a different order. */
function orderingToSorting(ordering: string): SortingState {
  const desc = ordering.startsWith("-")
  const key = desc ? ordering.slice(1) : ordering
  const id = (Object.keys(CHECK_ORDERING) as CheckColumnId[]).find(
    (c) => CHECK_ORDERING[c] === key
  )
  return id ? [{ id, desc }] : []
}
function sortingToOrdering(s: SortingState): string | undefined {
  const first = s.at(0)
  if (!first) return undefined
  const key = CHECK_ORDERING[first.id as CheckColumnId]
  if (!key) return undefined
  return `${first.desc ? "-" : ""}${key}`
}

/**
 * `/monitoring/checks` - every check in the tenant on the same rail the
 * History view has, with server paging and sorting. The status quick-tabs
 * and the dashboard donut both write `?status=`; the rail widens it to a
 * list. `?strip=7` draws each row's last seven days to scale.
 */
export function ChecksList({
  flappingOnly = false,
}: {
  /** The Flapping view: the same list pinned to `flapping=1`, rows
   * selectable, a bulk *Confirm not flapping* on the selection. */
  flappingOnly?: boolean
}) {
  const crumb = useMonitoringCrumb()
  const search = useSearch({ strict: false })
  const patch = useUrlPatch()
  const qc = useQueryClient()
  const [selected, setSelected] = useState<CheckListRow[]>([])

  const rail: RailFilters = Object.fromEntries(
    RAIL_KEYS.map((k) => [k, str(search[k])])
  )
  const status = str(search.status) ?? "all"
  const q = str(search.q) ?? ""
  const page = Number(str(search.page) ?? "1") || 1
  const ordering = str(search.ordering) ?? "-last_checked"
  // The Flapping view is *about* the bouncing, so its rows always carry the
  // last day to scale - the alternation is the picture, and a block opens
  // to its exact times. The Checks list keeps its seven-day switch.
  const strip = flappingOnly || str(search.strip) === "1"
  const stripDays = flappingOnly ? 1 : 7
  const flapping = flappingOnly ? "1" : str(search.flapping)
  // From the upgrade card: SSH checks without an accepted host key.
  const waiting = !flappingOnly && str(search.sign_in) === "waiting"

  const [draft, setDraft] = useState(q)
  useEffect(() => setDraft(q), [q])
  useEffect(() => {
    if (draft === q) return
    const t = setTimeout(
      () =>
        patch({ q: draft || undefined, page: undefined }, { replace: true }),
      300
    )
    return () => clearTimeout(t)
  }, [draft])

  // Asked about one object, the list answers for it wherever it sits.
  const names = !!(rail.device || rail.prefix)
  const params = useMemo(() => {
    const p = new URLSearchParams()
    for (const k of RAIL_KEYS) {
      const v = rail[k]
      if (v && k !== "status") p.set(k, v)
    }
    if (status !== "all") p.set("status", status)
    if (q) p.set("search", q)
    if (!names) p.set("working_site", "current")
    p.set("ordering", ordering)
    p.set("page", String(page))
    p.set("page_size", String(PAGE))
    if (strip) p.set("strip", String(stripDays))
    if (flapping) p.set("flapping", flapping)
    if (waiting) p.set("sign_in", "waiting")
    // Window figures from the rollups: one query for the page.
    p.set("with", "figures")
    p.set("days", "7")
    return p.toString()
  }, [rail, status, q, ordering, page, strip, stripDays, flapping, waiting])

  const query = useQuery({
    queryKey: ["monitoring-checks", params],
    queryFn: () => api<CheckListResponse>(`/api/monitoring/checks/?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  })
  const data = query.data
  const counts = data?.status_counts ?? {}
  const rows = data?.results ?? []
  const total = data?.count ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE))

  const columns = useMemo(() => {
    const cols = checkColumns(
      strip && data?.since && data.until
        ? {
            since: data.since,
            until: data.until,
            label: flappingOnly ? "24 hours" : "7 days",
            wide: flappingOnly,
          }
        : null,
      flappingOnly ? null : { label: "7d" }
    )
    return flappingOnly ? [selectionColumn<CheckListRow>(), ...cols] : cols
  }, [strip, data?.since, data?.until, flappingOnly])

  const confirmCalm = useMutation({
    mutationFn: (stateIds: string[]) =>
      api<{ cleared: number }>("/api/monitoring/flapping/clear/", {
        method: "POST",
        body: JSON.stringify({ state_ids: stateIds }),
      }),
    onSuccess: (d) => {
      toast.success(
        d.cleared === 1
          ? "Confirmed not flapping"
          : `Confirmed ${d.cleared} checks`
      )
      setSelected([])
      qc.invalidateQueries({ queryKey: ["monitoring-checks"] })
      qc.invalidateQueries({ queryKey: ["monitoring-flapping"] })
      qc.invalidateQueries({ queryKey: ["monitoring-stats"] })
    },
    onError: (err) => apiErrorToast(err),
  })

  const snapshot = (): FilterSnapshot => {
    const out: FilterSnapshot = {}
    for (const k of RAIL_KEYS) if (rail[k] && k !== "status") out[k] = rail[k]!
    if (status !== "all") out.status = status
    if (strip) out.strip = "1"
    return out
  }
  const restore = (snap: FilterSnapshot | null | undefined) => {
    const next: Record<string, string | undefined> = { page: undefined }
    for (const k of [...RAIL_KEYS, "strip"]) next[k] = undefined
    next.status = "all"
    for (const [k, v] of Object.entries(snap ?? {}))
      if (typeof v === "string") next[k] = v
      else if (Array.isArray(v)) next[k] = v.join(",")
    patch(next)
  }

  const railFilters: RailFilters = {
    ...rail,
    status: status === "all" ? undefined : status,
    flapping: flappingOnly ? undefined : flapping,
  }

  return (
    <ListPageShell
      {...crumb}
      title={flappingOnly ? "Flapping" : "Checks"}
      count={data ? total : undefined}
      rail={
        <MonitoringRail
          facets={data?.facets ?? {}}
          filters={railFilters}
          onChange={(p) =>
            patch({
              ...p,
              // The rail writes the same param the tabs do; an empty facet
              // is "all" in the URL, which the route's default already is.
              ...("status" in p ? { status: p.status ?? "all" } : {}),
            })
          }
          statusKey="status"
          showFlapping={!flappingOnly}
        />
      }
      search={{
        value: draft,
        onChange: setDraft,
        placeholder: "Address, DNS name, device, check…",
      }}
      savedViews={{
        objectType: flappingOnly ? "monitoring-flapping" : "monitoring-check",
        filters: {
          snapshot,
          restore,
          activeCount: railActiveCount(railFilters) + (strip ? 1 : 0),
        },
      }}
      // The status quick-tabs sit over the table, so the header stays one
      // row: title, saved views, search, the seven-day switch.
      summary={
        <div className="flex flex-wrap items-center gap-2">
          {waiting && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => patch({ sign_in: undefined, page: undefined })}
            >
              SSH checks that don't sign in <X className="h-3 w-3" />
            </Button>
          )}
          <SegmentedTabs
            label="Status"
            wrap
            value={TABS.some((t) => t.value === status) ? status : "all"}
            onValueChange={(s) =>
              patch({ status: s === "all" ? "all" : s, page: undefined })
            }
            items={TABS.map((t) => ({ ...t, count: counts[t.value] ?? 0 }))}
          />
        </div>
      }
      actions={
        <>
          {!flappingOnly && (
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Switch
                checked={strip}
                onCheckedChange={(v) => patch({ strip: v ? "1" : undefined })}
                aria-label="Show seven days of status per row"
              />
              7 days
            </label>
          )}
        </>
      }
      query={query}
    >
      <DataTable<CheckListRow>
        columns={columns}
        data={rows}
        tableId="monitoring-checks"
        exportName="monitoring-checks"
        exportTitle="Checks"
        flexColumn={flappingOnly ? "strip" : "check"}
        onSelectedRowsChange={flappingOnly ? setSelected : undefined}
        exportAll={async () => {
          const out: CheckListRow[] = []
          for (let p = 1; p <= 25; p++) {
            const all = new URLSearchParams(params)
            all.set("page", String(p))
            all.set("page_size", "200")
            all.delete("strip")
            all.delete("with")
            const r = await api<CheckListResponse>(
              `/api/monitoring/checks/?${all}`
            )
            out.push(...r.results)
            if (out.length >= r.count) break
          }
          return out
        }}
        serverPagination={{
          page,
          pageCount: pages,
          totalRows: total,
          onPageChange: (p) => patch({ page: p === 1 ? undefined : String(p) }),
        }}
        serverSorting={{
          sorting: orderingToSorting(ordering),
          onSortingChange: (s) =>
            patch({
              ordering: sortingToOrdering(s) ?? undefined,
              page: undefined,
            }),
        }}
      />
      {flappingOnly && selected.length > 0 && (
        <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center">
          <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
            <span className="pl-2 text-xs font-medium text-foreground">
              {selected.length} selected
            </span>
            <span className="h-4 w-px bg-border" />
            <Button
              writes="POST /api/monitoring/flapping/clear/"
              size="sm"
              variant="ghost"
              className="h-7 px-2"
              disabled={confirmCalm.isPending}
              onClick={() => confirmCalm.mutate(selected.map((r) => r.id))}
            >
              {confirmCalm.isPending ? "Confirming…" : "Confirm not flapping"}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-7 w-7 p-0"
              onClick={() => setSelected([])}
              aria-label="Clear selection"
            >
              <X className="h-3 w-3" />
            </Button>
          </div>
        </div>
      )}
    </ListPageShell>
  )
}
