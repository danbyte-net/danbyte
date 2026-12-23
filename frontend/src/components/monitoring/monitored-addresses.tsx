import { useCallback, useEffect, useMemo, useState } from "react"
import { useNavigate, useSearch } from "@tanstack/react-router"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import type { SortingState } from "@tanstack/react-table"
import { Grid3x3, Search, X } from "lucide-react"

import { api } from "@/lib/api"
import type {
  MonitoredAddress,
  AddressState,
  MonitoredAddresses,
  MonitoringBoard,
} from "@/lib/api"
import { useFitTable } from "@/lib/fit-table"
import { ListToolbarContext } from "@/lib/list-toolbar"
import { useUrlPatch } from "@/lib/use-url-state"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { cn } from "@/lib/utils"
import { monitoredAddressColumns } from "@/components/columns/monitored-address-columns"
import type { MonitoredAddressColumn } from "@/components/columns/monitored-address-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Section } from "@/components/ui/section"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { ProblemSection } from "./address-problems"
import { AddressStateBadge, AddressStates } from "./address-state"
import { StatusBoard } from "./status-board"

export type AddressScope =
  { prefix: string } | { device: string } | { virtual_machine: string }

const REFRESH_MS = 60_000

/**
 * Which addresses, and how they are: the table on the Monitoring tab of a
 * prefix, a device and a VM. The server filters, sorts and pages, so it is the
 * same for twelve addresses and for four thousand. A prefix has a band above
 * it: what is wrong, `beside` (its discovery), and its addresses as squares.
 */
export function MonitoredAddressSection({
  scope,
  omit,
  actions,
  badge,
  beside,
  empty,
  atLeast = 0,
}: {
  scope: AddressScope
  omit?: MonitoredAddressColumn[]
  actions?: React.ReactNode
  badge?: React.ReactNode
  /** The middle of the band, for a prefix. */
  beside?: React.ReactNode
  /** Said when there are no addresses at all. */
  empty: string
  /** Nothing is drawn below this many: a VM's one address says it all in the
   * checks under it. */
  atLeast?: number
}) {
  const navigate = useNavigate()
  const patch = useUrlPatch()
  const { state: raw } = useSearch({ strict: false })
  const state = typeof raw === "string" && raw ? raw : undefined
  const { values, setPref } = useUserPrefs()
  const size = Math.min(Number(values.page_size) || 25, 200)
  const [draft, setDraft] = useState("")
  const [search, setSearch] = useState("")
  const [sorting, setSorting] = useState<SortingState>([])
  const [page, setPage] = useState(1)
  // The address whose square was clicked: its page, and its row marked.
  const [at, setAt] = useState<string | null>(null)
  const [hot, setHot] = useState<string | null>(null)
  useEffect(() => {
    const t = setTimeout(() => setSearch(draft.trim()), 300)
    return () => clearTimeout(t)
  }, [draft])
  const turn = (to: number) => {
    setAt(null)
    setPage(to)
  }
  const setState = (s: string | undefined) => {
    turn(1)
    patch({ state: s })
  }

  const params = new URLSearchParams(scope)
  if (state) params.set("state", state)
  if (search) params.set("search", search)
  if (sorting.length)
    params.set("ordering", `${sorting[0].desc ? "-" : ""}${sorting[0].id}`)
  params.set("page_size", String(size))
  if (at) params.set("at", at)
  else params.set("page", String(page))
  const q = useQuery({
    queryKey: ["monitored-addresses", params.toString()],
    queryFn: () =>
      api<MonitoredAddresses>(`/api/monitoring/addresses/?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
  })
  const prefixId = "prefix" in scope ? scope.prefix : null
  const boardOn = values.monitoring_board !== false
  const board: MonitoringBoard | undefined = useQuery({
    queryKey: ["monitored-addresses", "board", prefixId],
    queryFn: () =>
      api<MonitoringBoard>(
        `/api/monitoring/addresses/board/?prefix=${prefixId}`
      ),
    enabled: !!prefixId,
    refetchInterval: REFRESH_MS,
  }).data
  const drawable = board && board.kind !== "none" ? board : undefined
  const squares = drawable && boardOn ? drawable : undefined
  const d = q.data
  const columns = useMemo(
    () =>
      monitoredAddressColumns({
        strip: d ? { since: d.since, until: d.until } : null,
        omit,
      }),
    [d, omit]
  )
  // The row that was asked for comes into view.
  useEffect(() => {
    if (at && !q.isPlaceholderData)
      document
        .querySelector("tr.asked-for")
        ?.scrollIntoView({ block: "nearest" })
  }, [at, q.isPlaceholderData, d])

  const table = useFitTable(d)
  const states = d && d.total > 0 && (
    <AddressStates counts={d.counts} state={state} onState={setState} />
  )
  // Nothing wrong: the counts take the place of the problems, and the table
  // starts a row higher.
  const calm = !!board && board.problem_count === 0

  if (atLeast && (!d || d.total < atLeast)) return null
  return (
    <div className="space-y-6">
      {prefixId && (
        <div
          className={cn(
            "grid items-start gap-6",
            squares
              ? "grid-cols-[minmax(0,1fr)_auto] xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]"
              : "lg:grid-cols-2"
          )}
        >
          <ProblemSection
            board={board}
            counts={calm && states}
            onAll={setState}
          />
          {squares && (
            <div className="row-span-2 xl:order-last xl:row-span-1">
              <Section
                title="By address"
                actions={
                  // The map fades what the filter leaves out: say so here too.
                  state && (
                    <span className="flex items-center gap-2 text-xs">
                      {state === "problem" ? (
                        <Badge variant="destructive">Problems</Badge>
                      ) : (
                        <AddressStateBadge state={state as AddressState} />
                      )}
                      <Button
                        variant="link"
                        size="sm"
                        className="h-auto p-0 text-xs"
                        onClick={() => setState(undefined)}
                      >
                        Show all
                      </Button>
                    </span>
                  )
                }
              >
                <StatusBoard
                  board={squares}
                  state={state}
                  hot={hot ?? at}
                  onAddress={(id) => {
                    patch({ state: undefined })
                    setDraft("")
                    setSearch("")
                    setAt(id)
                  }}
                  onBlock={(cidr) => {
                    setDraft(cidr.replace(/\.0\/24$/, "."))
                    turn(1)
                  }}
                />
              </Section>
            </div>
          )}
          {beside}
        </div>
      )}
      <Section
        title="Addresses"
        count={d?.total}
        badge={
          <>
            {badge}
            {!calm && states}
          </>
        }
        actions={actions}
      >
        {q.isLoading ? (
          <Loading />
        ) : !d ? (
          <QueryError error={q.error} />
        ) : d.total === 0 ? (
          <EmptyState title="No addresses">{empty}</EmptyState>
        ) : (
          <OneToolbar
            tools={
              <>
                <div className="relative w-72">
                  <Search className="absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    value={draft}
                    onChange={(e) => {
                      setDraft(e.target.value)
                      turn(1)
                    }}
                    placeholder="Address, name, device, check…"
                    aria-label="Search addresses"
                    className="h-8 pl-8 text-xs"
                  />
                </div>
                {drawable && (
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        variant={boardOn ? "secondary" : "outline"}
                        size="icon"
                        className="h-8 w-8"
                        aria-pressed={boardOn}
                        aria-label="Show addresses as squares"
                        onClick={() => setPref("monitoring_board", !boardOn)}
                      >
                        <Grid3x3 className="h-3.5 w-3.5" />
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent variant="panel">
                      Show addresses as squares
                    </TooltipContent>
                  </Tooltip>
                )}
                {(state || draft) && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      setState(undefined)
                      setDraft("")
                    }}
                  >
                    <X className="h-3.5 w-3.5" /> Show all
                  </Button>
                )}
              </>
            }
          >
            <div ref={table} className="group/fit">
              <DataTable<MonitoredAddress>
                columns={columns}
                data={d.results}
                tableId="monitored-addresses"
                exportName="monitored-addresses"
                flexColumn="strip"
                refreshing={q.isPlaceholderData}
                rowClassName={(r) =>
                  r.id === at ? "asked-for bg-muted" : undefined
                }
                onRowHover={(r) => setHot(r?.id ?? null)}
                onRowClick={(r) =>
                  void navigate({
                    to: "/ips/$id",
                    params: { id: r.id },
                    search: { tab: "monitoring" },
                  })
                }
                exportAll={async () => {
                  const out: MonitoredAddress[] = []
                  const all = new URLSearchParams(params)
                  all.delete("at")
                  all.set("page_size", "200")
                  for (let n = 1; n <= 50; n++) {
                    all.set("page", String(n))
                    const r = await api<MonitoredAddresses>(
                      `/api/monitoring/addresses/?${all}`
                    )
                    out.push(...r.results)
                    if (out.length >= r.count || !r.results.length) break
                  }
                  return out
                }}
                serverPagination={{
                  page: d.page,
                  pageCount: Math.max(1, Math.ceil(d.count / size)),
                  totalRows: d.count,
                  onPageChange: turn,
                }}
                serverSorting={{
                  sorting,
                  onSortingChange: (s) => {
                    setSorting(s)
                    turn(1)
                  },
                }}
              />
            </div>
          </OneToolbar>
        )}
      </Section>
    </div>
  )
}

/** One row over the table: these controls, and the table's own Download and
 * Columns at its end, as on a list page (lib/list-toolbar.ts). */
export function OneToolbar({
  tools,
  children,
}: {
  tools: React.ReactNode
  children: React.ReactNode
}) {
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  const [owner, setOwner] = useState<string | null>(null)
  const claim = useCallback((id: string) => {
    setOwner((cur) => cur ?? id)
    return () => setOwner((cur) => (cur === id ? null : cur))
  }, [])
  const toolbar = useMemo(() => ({ slot, owner, claim }), [slot, owner, claim])
  return (
    <ListToolbarContext.Provider value={toolbar}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        {tools}
        <div ref={setSlot} className="contents" />
      </div>
      {children}
    </ListToolbarContext.Provider>
  )
}
