import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type React from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import type { ColumnDef, SortingState } from "@tanstack/react-table"

import { api } from "@/lib/api"
import type { Paginated } from "@/lib/api"
import { decodeText, useListSearch, useSearchWriter } from "@/lib/url-filters"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { useServerTableFilters } from "@/components/table-filters"
import { useDefaultView } from "@/components/saved-views"
import type {
  FilterSnapshot,
  ServerFacetExtra,
  ServerFacets,
} from "@/components/table-filters"

// ─── A list paged, sorted and filtered on the server (#482, #487) ────────
//
// The Devices, Interfaces, Cables and Virtual machines lists - and Prefixes,
// VLANs, Circuits and Racks (#549) - fetch one page at a time instead of
// walking the whole list with apiAll (which stopped at 10,000 rows and took
// seconds): the page, its sort, the search box and the rail's selection all
// go to the API (api/list_table.py), which answers the page in the
// `view=table` row (slim where the list's spec says). The rail's counts come from
// `<list>/facets/`, over every row the other filters leave. Everything lives
// in the URL as on any list page: `?page=3&ordering=-site&status=…&q=…`.
//
//   const list = useServerList({ endpoint: "/api/devices/", queryKey: "devices",
//     columns, facets: ["status", "role", "site", "tags"] })
//   <ListPageShell count={list.total} rail={list.rail} query={list.query} …>
//     <DataTable data={list.rows} columns={list.columns} {...list.tableProps} />

/** Rows per request when a download or "Select all" walks the list. */
const WALK_CHUNK = 1000
/** The largest page a list asks for (the API's large-page threshold). */
const MAX_PAGE = 1000

export interface FacetCounts {
  facets: ServerFacets
  sortable: string[]
}

export interface ServerListOpts<T> {
  /** The list endpoint, with its trailing slash: `/api/devices/`. */
  endpoint: string
  /** First element of every query key - what a write invalidates
   * (`["devices"]`). */
  queryKey: string
  columns: ColumnDef<T, unknown>[]
  /** The facets the server counts (api/list_specs.py), by column id. */
  facets: string[]
  /** Server facets no column carries. */
  extraFacets?: ServerFacetExtra[]
  /** A facet kept under another URL param (a legacy deep-link name). */
  facetParams?: Record<string, string>
  /** Params every request carries, e.g. the VM list's `device`. */
  params?: Record<string, string | undefined>
  /** The search box's URL param. */
  searchKey?: string
  /** The list's saved-view object type (`"device"`): a visit with no
   * filter in the URL waits for the pinned view and opens with it (#523).
   * Returns `savedViews` for `ListPageShell`. */
  savedViews?: string
  /** The endpoint takes no advanced filter: the rail leaves it off. */
  noExpression?: boolean
  /** Replaces the rail's "Filters" heading (a Filters / Tree switch). */
  railHead?: React.ReactNode
  /** Controls the rail shows under its facets (a page's own toggle). */
  railExtras?: React.ReactNode
  /** Custom fields the rail facets, by key: their `cf_<key>` facets are
   * counted with the others (the list's spec must allow them). */
  customFacets?: string[]
  /** Tokens every page's `include` carries beside the catalog columns',
   * e.g. the rack list's `ports`. */
  include?: string[]
  /** Last part of the page query's key, for an invalidation that picks
   * queries by it (`WITH_PORTS` in lib/port-utilization). */
  pageKeyTail?: string
  /** Page state a saved view keeps beside the rail (the prefix list's free
   * space): merged into the snapshot and restored from it. */
  viewExtras?: {
    save: () => FilterSnapshot
    restore: (saved: FilterSnapshot | null | undefined) => void
  }
}

const str = (v: unknown) => decodeText(v)

/** `ordering` ↔ the table's sort state: the column id, `-` for descending. */
export function orderingToSorting(ordering: string): SortingState {
  if (!ordering) return []
  const desc = ordering.startsWith("-")
  return [{ id: desc ? ordering.slice(1) : ordering, desc }]
}

export function sortingToOrdering(s: SortingState): string | undefined {
  const first = s.at(0)
  return first ? `${first.desc ? "-" : ""}${first.id}` : undefined
}

/** The top-level row fields catalog columns read (`site.region` → `site`);
 * custom fields ride every slim row already. */
export function includeFields(columnIds: string[]): string[] {
  const out = new Set<string>()
  for (const id of columnIds) {
    if (id.startsWith("cf_") || id.startsWith("custom_fields")) continue
    out.add(id.split(".")[0])
  }
  return [...out].sort()
}

export function useServerList<T extends { id: string }>(
  opts: ServerListOpts<T>
) {
  const { endpoint, queryKey } = opts
  const search = useListSearch()
  const write = useSearchWriter()
  const q = str(search[opts.searchKey ?? "q"]).trim()
  const page = Math.max(1, Math.floor(Number(str(search.page)) || 1))
  const ordering = str(search.ordering)

  const { values: prefs, setPref, isLoading: prefsLoading } = useUserPrefs()
  const prefSize = Number(prefs.page_size) || 25
  const pageSize = prefSize > 0 ? Math.min(prefSize, MAX_PAGE) : MAX_PAGE

  const fixed = useMemo(() => {
    const out: Record<string, string> = {}
    for (const [k, v] of Object.entries(opts.params ?? {}))
      if (v !== undefined && v !== "") out[k] = v
    // Still the list, whatever its page adds: keep the working site's rows.
    if (Object.keys(out).length) out.working_site = "current"
    return out
  }, [JSON.stringify(opts.params ?? {})])

  // The page's rows feed the rail's wording and the advanced filter's field
  // list; the rail's selection feeds the page's request.
  const [rows, setRows] = useState<T[]>([])
  const [counts, setCounts] = useState<FacetCounts | undefined>()
  const filters = useServerTableFilters(opts.columns, rows, {
    facets: opts.facets,
    extra: opts.extraFacets,
    params: opts.facetParams,
    counts: counts?.facets,
    railHead: opts.railHead,
    railExtras: opts.railExtras,
    noExpression: opts.noExpression,
  })

  // Search, the rail and the fixed params: what the rows answer to.
  const filterParams = useMemo(() => {
    const p = new URLSearchParams(fixed)
    if (q) p.set("search", q)
    for (const [k, v] of Object.entries(filters.apiParams)) p.set(k, v)
    return p.toString()
  }, [fixed, q, filters.apiParams])

  // The pinned view, applied before the first request: a big list's
  // unfiltered page is exactly what the pin is there to skip (#523).
  const searchKey = opts.searchKey ?? "q"
  const writeQ = useCallback(
    (v: string) =>
      write((prev) => ({ ...prev, [searchKey]: v === "" ? undefined : v })),
    [write, searchKey]
  )
  const extrasRef = useRef(opts.viewExtras)
  extrasRef.current = opts.viewExtras
  const { snapshot: railSnapshot, restore: railRestore } = filters
  const viewFilters = useMemo(
    () => ({
      snapshot: (): FilterSnapshot => ({
        ...railSnapshot(),
        ...extrasRef.current?.save(),
      }),
      restore: (saved: FilterSnapshot | null | undefined) => {
        railRestore(saved)
        extrasRef.current?.restore(saved)
      },
      activeCount: filters.activeCount,
    }),
    [railSnapshot, railRestore, filters.activeCount]
  )
  const defaultView = useDefaultView({
    objectType: opts.savedViews ?? "",
    q,
    onQ: writeQ,
    filters: viewFilters,
    enabled: !!opts.savedViews,
  })
  // The page size is a preference too: asking before it is in fetched the
  // first page twice, at 25 and then at the real size.
  const ready = !defaultView.holding && !prefsLoading

  const customFacets = (opts.customFacets ?? []).join(",")
  const facetsParams = useMemo(() => {
    const p = new URLSearchParams(filterParams)
    if (customFacets) p.set("cf_facets", customFacets)
    return p.toString()
  }, [filterParams, customFacets])
  const facetsQuery = useQuery({
    queryKey: [queryKey, "facets", facetsParams],
    queryFn: () =>
      api<FacetCounts>(
        `${endpoint}facets/${facetsParams ? `?${facetsParams}` : ""}`
      ),
    placeholderData: keepPreviousData,
    staleTime: 30_000,
    enabled: ready,
  })
  useEffect(() => setCounts(facetsQuery.data), [facetsQuery.data])

  const sortableSig = (facetsQuery.data?.sortable ?? []).join(" ")
  const sortable = useMemo(() => {
    const set = new Set(sortableSig.split(" "))
    // Custom fields sort by their key; the server takes any of them.
    return (id: string) => set.has(id) || id.startsWith("cf_")
  }, [sortableSig])
  // A sort the server cannot do (an old link, a column since removed) is
  // dropped rather than failing the page.
  const effectiveOrdering =
    ordering && facetsQuery.data && !sortable(ordering.replace(/^-/, ""))
      ? ""
      : ordering

  const [include, setInclude] = useState<string[]>([])
  const onAutoFieldsChange = useCallback((ids: string[]) => {
    const next = includeFields(ids)
    setInclude((prev) => (prev.join(",") === next.join(",") ? prev : next))
  }, [])

  const fixedInclude = (opts.include ?? []).join(",")
  const pageUrl = useCallback(
    (n: number, size: number) => {
      const p = new URLSearchParams(filterParams)
      p.set("view", "table")
      p.set("page", String(n))
      p.set("page_size", String(size))
      if (effectiveOrdering) p.set("ordering", effectiveOrdering)
      const wanted = [
        ...new Set([
          ...(fixedInclude ? fixedInclude.split(",") : []),
          ...include,
        ]),
      ]
      if (wanted.length) p.set("include", wanted.join(","))
      return `${endpoint}?${p.toString()}`
    },
    [endpoint, filterParams, effectiveOrdering, include, fixedInclude]
  )

  const query = useQuery({
    queryKey: [
      queryKey,
      "page",
      pageUrl(page, pageSize),
      ...(opts.pageKeyTail ? [opts.pageKeyTail] : []),
    ],
    queryFn: () => api<Paginated<T>>(pageUrl(page, pageSize)),
    placeholderData: keepPreviousData,
    enabled: ready,
  })
  const data = query.data
  useEffect(() => setRows(data?.results ?? []), [data])
  const total = data?.count ?? 0
  const pageCount = Math.max(1, Math.ceil(total / pageSize))

  // A filter or sort change starts over on page one; a page past the end
  // (rows deleted, a shorter list) steps back to the last.
  const scope = `${filterParams}|${effectiveOrdering}`
  const lastScope = useRef(scope)
  useEffect(() => {
    if (lastScope.current === scope) return
    lastScope.current = scope
    if (page !== 1) write((prev) => ({ ...prev, page: undefined }))
  }, [scope])
  useEffect(() => {
    if (data && !query.isPlaceholderData && page > pageCount)
      write((prev) => ({
        ...prev,
        page: pageCount > 1 ? String(pageCount) : undefined,
      }))
  }, [data, page, pageCount])

  const setPage = useCallback(
    (n: number) =>
      write((prev) => ({ ...prev, page: n > 1 ? String(n) : undefined })),
    [write]
  )

  /** Every row the filters match, a chunk at a time - the Download. */
  const exportAll = useCallback(async () => {
    const out: T[] = []
    for (let n = 1; ; n++) {
      const r = await api<Paginated<T>>(pageUrl(n, WALK_CHUNK))
      out.push(...r.results)
      if (!r.next || r.results.length === 0) break
    }
    return out
  }, [pageUrl])

  /** Every id the filters match, in the list's order - "Select all",
   * the SBOM and the PDF report of the filtered list. */
  const allIds = useCallback(async () => {
    const p = new URLSearchParams(filterParams)
    if (effectiveOrdering) p.set("ordering", effectiveOrdering)
    const r = await api<{ results: string[] }>(
      `${endpoint}table-ids/?${p.toString()}`
    )
    return r.results
  }, [endpoint, filterParams, effectiveOrdering])

  const tableProps = {
    serverPagination: {
      page,
      pageCount,
      totalRows: total,
      onPageChange: setPage,
      pageSize,
      onPageSizeChange: (n: number) => {
        setPref("page_size", n)
        setPage(1)
      },
      selectAll: allIds,
      selectionScope: filterParams,
    },
    serverSorting: {
      sorting: orderingToSorting(effectiveOrdering),
      onSortingChange: (s: SortingState) =>
        write((prev) => ({
          ...prev,
          ordering: sortingToOrdering(s),
          page: undefined,
        })),
      sortable,
    },
    onAutoFieldsChange,
    exportAll,
    refreshing: query.isPlaceholderData,
  }

  return {
    rows: data?.results ?? [],
    // Waiting for the pin or the page size reads as loading, not as an
    // empty list.
    query: ready ? query : { ...query, isLoading: true },
    facetsQuery,
    total,
    search: q,
    filterParams,
    allIds,
    exportAll,
    tableProps,
    rail: filters.rail,
    /** `columns` with the rail wired into their facet cells. */
    columns: filters.columns,
    /** Wire another column set (one built from the page's rows) to the rail
     * - see `wireFacetColumns`. */
    selectedValues: filters.selectedValues,
    toggleValue: filters.toggleValue,
    snapshot: viewFilters.snapshot,
    restore: viewFilters.restore,
    activeCount: filters.activeCount,
    /** Whether the list is in its own order (no column sort picked). */
    defaultOrder: !effectiveOrdering,
    /** `ListPageShell`'s `savedViews`, when the list has them. */
    savedViews: opts.savedViews
      ? {
          objectType: opts.savedViews,
          filters: viewFilters,
          defaultView,
        }
      : undefined,
  }
}
