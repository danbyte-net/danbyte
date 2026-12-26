import { useMemo } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useQuery, keepPreviousData } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { ChangeAction, ChangeLogEntry, Paginated } from "@/lib/api"
import { VIA_OPTIONS } from "@/lib/audit-source"
import { Combobox } from "@/components/ui/combobox"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { DataTable } from "@/components/data-table"
import { FormCheckbox } from "@/components/forms"
import { FilterRail } from "@/components/filter-rail"
import { ListPageShell } from "@/components/list-page-shell"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { useMe } from "@/lib/use-me"
import { useCurrentHref } from "@/lib/return-to"
import {
  useUrlEnum,
  useUrlInt,
  useUrlPatch,
  useUrlText,
} from "@/lib/use-url-state"
import {
  ACCESS_OPTIONS,
  ACTION_TABS,
  TYPE_OPTIONS,
  buildChangeLogColumns,
} from "@/components/columns/change-log-columns"

export const Route = createFileRoute("/audit-log")({
  // Declared so the filters survive navigation: params a route doesn't
  // validate are dropped when the router rebuilds the location, which is
  // what reset the filters on Back (#109).
  validateSearch: (
    s: Record<string, unknown>
  ): {
    action?: string
    type?: string
    via?: string
    syncs?: string
    user?: string
    q?: string
    page?: number
  } => {
    const out: {
      action?: string
      type?: string
      via?: string
      syncs?: string
      user?: string
      q?: string
      page?: number
    } = {}
    for (const k of ["action", "type", "via", "syncs", "user", "q"] as const) {
      if (typeof s[k] === "string" && s[k]) out[k] = s[k] as string
    }
    const page = Number(s.page)
    if (Number.isFinite(page) && page > 1) out.page = Math.round(page)
    return out
  },
  component: AuditLogPage,
})

function AuditLogPage() {
  // Filters and the page live in the URL (#109): navigate into an entry, hit
  // back, and the view is exactly where it was - like every other list. A
  // filter change and the page-1 reset go through ONE patch call; two setters
  // in the same tick would drop one (see useUrlPatch).
  const patch = useUrlPatch()
  const { canManage, canManageDeployment } = useMe()
  const types =
    canManage || canManageDeployment
      ? [TYPE_OPTIONS[0], ...ACCESS_OPTIONS, ...TYPE_OPTIONS.slice(1)]
      : TYPE_OPTIONS
  const [action] = useUrlEnum<ChangeAction | "all">("action", "all", [
    "all",
    "create",
    "update",
    "delete",
    "reveal",
    "connect",
  ])
  const [type] = useUrlText("type", "all")
  const [via] = useUrlEnum("via", "all", ["all", "ui", "api", "chat", "system"])
  const [user] = useUrlText("user")
  const syncs = useUrlText("syncs")[0] === "show"
  const [search] = useUrlText("q", "", { replace: true })
  const [page, setPage] = useUrlInt("page", 1, { min: 1 })
  const drop = (v: string, dflt: string) => (v === dflt ? undefined : v)
  const setAction = (v: ChangeAction | "all") =>
    patch({ action: drop(v, "all"), page: undefined })
  const setType = (v: string) =>
    patch({ type: drop(v, "all"), page: undefined })
  const setVia = (v: string) => patch({ via: drop(v, "all"), page: undefined })
  const setSyncs = (on: boolean) =>
    patch({ syncs: on ? "show" : undefined, page: undefined })
  const setUser = (v: string) => patch({ user: drop(v, ""), page: undefined })
  const setSearch = (v: string) =>
    patch({ q: drop(v, ""), page: undefined }, { replace: true })

  // Explicit page_size: the API's default page is 10k rows (the SPA usually
  // paginates client-side), which made this page crawl on big logs (#59).
  const pageSize = 50
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  if (action !== "all") params.set("action", action)
  if (type === "access") params.set("access", "1")
  else if (type !== "all") params.set("object_type", type)
  if (via !== "all") params.set("via", via)
  if (syncs) params.set("routine", "1")
  if (user.trim()) params.set("user", user.trim())
  if (search.trim()) params.set("search", search.trim())

  const q = useQuery({
    queryKey: ["changelog", action, type, via, syncs, user, search, page],
    queryFn: () => api<Paginated<ChangeLogEntry>>(`/api/changelog/?${params}`),
    placeholderData: keepPreviousData,
  })
  // Who has actually made changes here - the User filter's options. Not
  // the user directory: it needs no user-management permission and lists
  // only actors visible to this caller.
  const actors = useQuery({
    queryKey: ["changelog-users"],
    queryFn: () => api<{ results: string[] }>("/api/changelog/users/"),
    staleTime: 5 * 60_000,
  })

  const rows = q.data?.results ?? []
  const total = q.data?.count ?? 0
  const pages = Math.max(1, Math.ceil(total / pageSize))

  // The list's own href travels with each row link, so the entry page can
  // come back to this exact filtered view.
  const href = useCurrentHref()
  const columns = useMemo<ColumnDef<ChangeLogEntry>[]>(
    () => buildChangeLogColumns(href),
    [href]
  )

  return (
    // Action is a page-level split of the whole log (server-side `action=`), so
    // it rides the canonical tab strip; object type is a rail facet; the free
    // text search is the shell's own box. All three reset to page 1.
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="flex h-10 shrink-0 items-center border-b border-border px-4 lg:px-6">
        <SegmentedTabs
          value={action}
          onValueChange={(v) => {
            setAction(v)
          }}
          items={ACTION_TABS}
        />
      </div>

      <ListPageShell
        title="Change log"
        count={q.data ? total : undefined}
        rail={
          <FilterRail
            active={
              [type !== "all", !!user.trim(), via !== "all"].filter(Boolean)
                .length
            }
            onClear={() =>
              patch({
                type: undefined,
                user: undefined,
                via: undefined,
                page: undefined,
              })
            }
          >
            {/* Single-select and server-side (`object_type=`), over the full
                fixed type list - so it stays a Select rather than a FacetGroup,
                whose per-option counts the changelog API doesn't report. */}
            <div>
              <h3 className="mb-1.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                Object type
              </h3>
              <Select
                value={type}
                onValueChange={(v) => {
                  setType(v)
                }}
              >
                <SelectTrigger
                  aria-label="Object type"
                  className="h-8 w-full text-xs"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {types.map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                      {o.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <h3 className="mb-1.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                User
              </h3>
              <Combobox
                value={user || null}
                onChange={(v) => setUser(v ?? "")}
                options={(actors.data?.results ?? []).map((u) => ({
                  value: u,
                  label: u,
                }))}
                noneLabel="All users"
                placeholder="All users"
                searchPlaceholder="Search users…"
                emptyText="No users yet."
                className="h-8 text-xs"
                aria-label="User"
              />
            </div>
            <div>
              <h3 className="mb-1.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                Source
              </h3>
              <Select
                value={via}
                onValueChange={(v) => {
                  setVia(v)
                }}
              >
                <SelectTrigger
                  aria-label="Source"
                  className="h-8 w-full text-xs"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {VIA_OPTIONS.map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                      {o.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <FormCheckbox
              label="Show syncs"
              info="Each sync and poll. They are recorded when Change log detail is on Everything."
              checked={syncs}
              onChange={setSyncs}
            />
          </FilterRail>
        }
        search={{
          value: search,
          onChange: setSearch,
          placeholder: "Search object…",
        }}
        query={q}
      >
        <DataTable
          data={rows}
          total={q.data?.count}
          columns={columns}
          // The table holds one 50-row page; an audit export must not be
          // silently truncated to it, nor to the API's page cap: walk the
          // pages instead of asking for one huge one (#452).
          exportAll={async () => {
            const all = new URLSearchParams(params)
            all.delete("page")
            all.delete("page_size")
            const r = await apiAll<ChangeLogEntry>(`/api/changelog/?${all}`)
            return r.results
          }}
          flexColumn="changes"
          tableId="audit-log"
          exportName="audit-log"
          exportTitle="Change log"
          serverPagination={{
            page,
            pageCount: pages,
            totalRows: total,
            onPageChange: setPage,
          }}
        />
      </ListPageShell>
    </div>
  )
}
