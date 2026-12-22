import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { useQueries, useQuery } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { useCallback, useEffect, useMemo, useState } from "react"
import { LayoutList } from "lucide-react"

import { api } from "@/lib/api"
import type { BulkStatusEntry, Paginated, Prefix } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { annotateNesting, contains, parseCidr } from "@/lib/prefix-tree"
import type { NestedPrefix } from "@/lib/prefix-tree"
import {
  blocksByParent,
  isFreeRow,
  layoutFreeRows,
  parseSize,
  scopeError,
} from "@/lib/prefix-free"
import type { FreeBlock, ListRow } from "@/lib/prefix-free"
import { createSearch } from "@/lib/prefix-free"
import { PrefixFreeRail, withFreeCells } from "@/components/prefix-free-rows"
import { cn } from "@/lib/utils"
import { PrefixPlanDialog } from "@/components/prefix-plan-dialog"
import type { FilterSnapshot } from "@/components/table-filters"
import { ColorBadge } from "@/components/cells/color-badge"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { buildPrefixColumns } from "@/components/columns/prefix-columns"
import { wireFacetColumns } from "@/components/table-filters"
import { useCustomFieldDefs } from "@/components/custom-field-display"
import { PrefixDeleteDialog } from "@/components/prefix-delete-dialog"
import { useViolationMap } from "@/components/compliance/violation-badge"
import { PrefixBulkBar } from "@/components/prefix-bulk-bar"
import { reportExport, useObjectReport } from "@/components/object-report"
import { isReserved } from "@/lib/site-plan"
import { useMe, objCan } from "@/lib/use-me"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { useWorkingSite } from "@/lib/use-working-site"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { FacetHeading } from "@/components/filter-rail"
import {
  decodeText,
  useListSearch,
  useSearchWriter,
  useUrlSearch,
} from "@/lib/url-filters"
import {
  AvailabilityFramePicker,
  useSlaStatus,
} from "@/components/monitoring/sla-status"
import { fetchPrefixStatuses } from "@/components/monitoring/bulk-status"
import { naturalCompare } from "@/lib/natural-sort"
import {
  RailModeSwitch,
  TreeOrFilterRail,
  WithinChip,
  narrowTreeRail,
  usePrefixTreeRail,
} from "@/components/prefix-tree-rail"

export const Route = createFileRoute("/prefixes/")({
  component: PrefixesPage,
  // `?status=<id>` / `?family=4|6` are the Status / Family facet params (the
  // rail keeps every filter in the URL), typed here for the dashboard
  // "Prefixes by status" and "Prefixes by family" links. Keys optional so a
  // plain /prefixes stays valid.
  validateSearch: (
    s: Record<string, unknown>
  ): { status?: string; family?: string } => {
    const out: { status?: string; family?: string } = {}
    if (typeof s.status === "string") out.status = s.status
    if (typeof s.family === "string") out.family = s.family
    return out
  },
})

// Stable empty fallback so `columns` (which depends on `monitoring`) keeps a
// constant identity while the status query loads - otherwise the columns
// churn every render and DataTable's selection effect loops.
const EMPTY_MON: Record<string, BulkStatusEntry> = {}

/** The rail's facets, counted and filtered by the server over every prefix
 * (api/list_specs.py), with one per custom field. Monitoring and SLA come
 * from other requests for the page's rows, so they stay out of the rail and
 * their headers don't sort. */
const PREFIX_FACETS = [
  "family",
  "status",
  "role",
  "dhcp",
  "vlan",
  "zone",
  "site",
  "utilisation",
  "vrfName",
  "tags",
]

const GROUPS = [
  { value: "vrf", label: "VRF" },
  { value: "site", label: "Site" },
] as const

// A list page with the free blocks of its parents (GET ?free=1).
type FreePage = Paginated<Prefix> & {
  free?: FreeBlock[]
  free_totals?: Record<string, number>
}

function PrefixesPage() {
  const { canDo } = useMe()
  const canAdd = canDo("prefix", "add")
  const navigate = useNavigate()
  const canEdit = canDo("prefix", "change")
  const canDelete = canDo("prefix", "delete")
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Prefix | null>(null)
  const [selectedRows, setSelectedRows] = useState<ListRow[]>([])

  // Free space (lib/prefix-free): `?free=1`, a size (`size=29`), Next
  // available (`next=1`) and a scope (`scope=10.20.0.0/19`), all in the URL.
  const search = useListSearch()
  const writeSearch = useSearchWriter()
  const showFree = decodeText(search.free) === "1"
  const nextOnly = decodeText(search.next) === "1"
  const [sizeText, setSizeText] = useUrlSearch("size")
  const [scopeText, setScopeText] = useUrlSearch("scope")
  const sizeUrl = decodeText(search.size)
  const scopeUrl = decodeText(search.scope).trim()
  const size = showFree ? parseSize(sizeUrl) : null
  const scope = showFree && scopeUrl && !scopeError(scopeUrl) ? scopeUrl : ""
  const freeParams = useMemo<Record<string, string>>(
    () =>
      showFree
        ? {
            free: "1",
            ...(size !== null ? { length: String(size) } : {}),
            ...(scope ? { scope } : {}),
          }
        : {},
    [showFree, size, scope]
  )
  const setFlag = useCallback(
    (key: string, on: boolean) =>
      writeSearch((prev) => ({ ...prev, [key]: on ? "1" : undefined })),
    [writeSearch]
  )

  // The Filters / Tree rail; a tree selection (`?within=`) or, with the
  // tree open, its VRF narrows the list on the server.
  const treeRail = usePrefixTreeRail("prefixes")
  const scopeParams = treeRail.scopeParams

  const cfQuery = useCustomFieldDefs("prefix")
  const cfDefs = useMemo(() => cfQuery.data?.results ?? [], [cfQuery.data])
  const cfKeys = useMemo(() => cfDefs.map((d) => d.key), [cfDefs])

  // The rail's suggestions read the page the server answered, which the
  // rail is built before: kept from the last answer.
  const [freePage, setFreePage] = useState<FreePage | undefined>()
  const sizeSuggestions = useMemo(() => {
    const blocks = freePage?.free ?? []
    const out: string[] = []
    for (const fam of [4, 6] as const) {
      const lens = blocks
        .filter((b) => b.family === fam)
        .map((b) => b.prefixlen)
      if (!lens.length) continue
      const top = Math.min(...lens)
      const end = fam === 4 ? 32 : Math.max(64, top)
      for (let n = top; n <= Math.min(end, top + 12); n++) out.push(`/${n}`)
    }
    return [...new Set(out)]
  }, [freePage])
  const scopeSuggestions = useMemo(() => {
    const totals = freePage?.free_totals ?? {}
    return (freePage?.results ?? [])
      .filter((p) => (totals[p.id] ?? 0) > 0)
      .slice(0, 50)
      .map((p) => p.cidr)
  }, [freePage])
  const sizeError =
    sizeText.trim() && parseSize(sizeText) === null
      ? "A length, e.g. /29."
      : null
  // Grouped by site only while the list holds more than one: with a working
  // site picked it would be a single group.
  const { values: prefs, setPref } = useUserPrefs()
  const working = useWorkingSite()
  const manySites = !working.site && working.count > 1
  const bySite = manySites && prefs.prefix_group === "site"
  const railExtras = (
    <>
      <RailModeSwitch mode={treeRail.mode} onChange={treeRail.setMode} />
      {manySites && (
        <div className="shrink-0">
          <FacetHeading label="Group by" />
          <SegmentedTabs
            label="Group by"
            items={GROUPS}
            value={bySite ? "site" : "vrf"}
            onValueChange={(v) => setPref("prefix_group", v)}
          />
        </div>
      )}
      <PrefixFreeRail
        show={showFree}
        onShow={(v) =>
          writeSearch((prev) => ({
            ...prev,
            free: v ? "1" : undefined,
            ...(v
              ? {}
              : { size: undefined, next: undefined, scope: undefined }),
          }))
        }
        size={sizeText}
        onSize={setSizeText}
        sizeError={sizeError}
        sizes={sizeSuggestions}
        next={nextOnly}
        onNext={(v) => setFlag("next", v)}
        scope={scopeText}
        onScope={setScopeText}
        scopeError={scopeError(scopeText)}
        scopes={scopeSuggestions}
      />
    </>
  )

  // Saved views keep the free-space switches with the facets.
  const viewExtras = useMemo(
    () => ({
      save: (): FilterSnapshot => {
        const out: FilterSnapshot = {}
        if (showFree) out.__free = "1"
        if (showFree && sizeUrl) out.__free_size = sizeUrl
        if (showFree && nextOnly) out.__free_next = "1"
        if (showFree && scopeUrl) out.__free_scope = scopeUrl
        return out
      },
      restore: (saved: FilterSnapshot | null | undefined) => {
        const text = (k: string) => {
          const v = saved?.[k]
          return typeof v === "string" ? v : undefined
        }
        writeSearch((prev) => ({
          ...prev,
          free: text("__free"),
          size: text("__free_size"),
          next: text("__free_next"),
          scope: text("__free_scope"),
        }))
      },
    }),
    [showFree, sizeUrl, nextOnly, scopeUrl, writeSearch]
  )

  // The rail's facet sources: the factory's columns, one per custom field.
  const facetColumns = useMemo<ColumnDef<ListRow>[]>(
    () =>
      buildPrefixColumns<ListRow>({
        omit: ["vrf"],
        cfDefs,
        vrfGroupColumn: true,
      }),
    [cfDefs]
  )
  // One page at a time from the server (#549), with the free blocks of its
  // parents when free space is on.
  const list = useServerList<ListRow>({
    endpoint: "/api/prefixes/",
    queryKey: "prefixes",
    columns: facetColumns,
    facets: [...PREFIX_FACETS, ...cfKeys.map((k) => `cf_${k}`)],
    customFacets: cfKeys,
    // A picked column sort takes the place of `ordering`.
    params: {
      ...freeParams,
      ...scopeParams,
      ...(bySite ? { ordering: "by_site" } : {}),
    },
    savedViews: "prefix",
    railExtras,
    viewExtras,
  })
  const { query, selectedValues, toggleValue } = list
  const data = query.data as FreePage | undefined
  useEffect(() => setFreePage(data), [data])
  const pageRows = list.rows

  // "+ N more free": the rest of one parent's blocks, fetched on demand.
  // Parents whose "+ N more free" row is open. View state, not a filter:
  // it resets with the free-space settings and is not worth a URL.
  const [expandedIds, setExpandedIds] = useState<readonly string[]>([])
  useEffect(() => setExpandedIds([]), [freeParams])
  const expanded = useMemo(() => new Set(expandedIds), [expandedIds])
  const extraQueries = useQueries({
    queries: expandedIds.map((id) => ({
      queryKey: ["prefix-available", id, freeParams],
      queryFn: () =>
        api<FreeBlock[]>(
          `/api/prefixes/available/?${new URLSearchParams({
            within: id,
            limit: "256",
            ...(freeParams.length ? { length: freeParams.length } : {}),
            ...(freeParams.scope ? { scope: freeParams.scope } : {}),
          }).toString()}`
        ),
    })),
  })
  const extraSig = extraQueries.map((x) => x.dataUpdatedAt).join(",")
  const freeBlocks = useMemo(() => {
    const map = blocksByParent(data?.free ?? [])
    expandedIds.forEach((id, i) => {
      const got = extraQueries[i]?.data
      if (got) map.set(id, got)
    })
    return map
    // extraSig stands in for the fetched blocks' identity.
  }, [data, expandedIds, extraSig])
  const freeTotals = useMemo(() => data?.free_totals ?? {}, [data])

  // Monitoring roll-up status for the page's prefixes (separate query so the
  // api app stays decoupled from the monitoring app), merged into the table
  // as a status column.
  const prefixIds = useMemo(() => pageRows.map((r) => r.id), [pageRows])
  // Create under a parent only where the server would accept it: a
  // site-limited creator gets no Create under shared or another site's space.
  const canCreateIn = useCallback(
    (parentId: string) => {
      const parent = pageRows.find((r) => r.id === parentId)
      return (
        canAdd &&
        !isReserved(parent?.status) &&
        objCan(parent, "add_child", true)
      )
    },
    [pageRows, canAdd]
  )
  const monQuery = useQuery({
    queryKey: ["prefix-mon-status", prefixIds],
    // POST - a page of UUIDs makes a URL longer than proxy request-line
    // limits (gunicorn 400s at ~110 ids), which blanked the whole column.
    // Batched to the server's bound (#430).
    queryFn: () => fetchPrefixStatuses(prefixIds),
    enabled: prefixIds.length > 0,
  })
  const monitoring = monQuery.data?.statuses ?? EMPTY_MON
  const sla = useSlaStatus("prefix", prefixIds)
  const tagSelection = selectedValues("tags")

  // In the list's own order the server sends the global table, then each
  // VRF by name, each in address order: the page nests by containment
  // within it and groups by VRF. Sorted by a column, the rows stay flat.
  const nested = list.defaultOrder
  const rows = useMemo<NestedPrefix[]>(() => {
    if (!nested)
      return pageRows.map((p) => ({ ...p, _depth: 0, _parentId: null }))
    if (bySite) {
      // The server's order: site by site, then VRF and address. A prefix
      // nests under one of its own site only.
      const sites = new Map<string, Prefix[]>()
      for (const p of pageRows) {
        const id = p.site?.id ?? ""
        sites.set(id, [...(sites.get(id) ?? []), p])
      }
      return [...sites.values()].flatMap(annotateNesting)
    }
    const out = annotateNesting(pageRows)
    return out.sort((a, b) => {
      const av = a.vrf ? 1 : 0
      const bv = b.vrf ? 1 : 0
      if (av !== bv) return av - bv // Global first
      const an = a.vrf?.name ?? ""
      const bn = b.vrf?.name ?? ""
      if (an !== bn) return naturalCompare(an, bn) // then VRF name
      // Don't re-sort by CIDR - annotateNesting already laid out a stable
      // depth-first parent→child order within each VRF.
      return 0
    })
  }, [pageRows, nested, bySite])

  // Free rows between the real ones; never selected, exported or counted.
  const listRows = useMemo<ListRow[]>(
    () =>
      showFree
        ? layoutFreeRows(rows, {
            blocks: freeBlocks,
            totals: freeTotals,
            expanded,
            collapsed: size !== null ? 16 : 8,
            sized: size !== null,
            nextOnly: size !== null && nextOnly,
          })
        : rows,
    [showFree, rows, freeBlocks, freeTotals, expanded, size, nextOnly]
  )

  // "Plan subnets…" in the toolbar when one parent is in scope: the most
  // specific listed parent holding the scope, else the only root row.
  const planTarget = useMemo<Prefix | null>(() => {
    if (!showFree) return null
    if (scope) {
      const s = parseCidr(scope)
      let best: { p: Prefix; len: number } | null = null
      for (const p of pageRows) {
        const c = parseCidr(p.cidr)
        if (!s || !c) continue
        const same =
          c.family === s.family &&
          c.start === s.start &&
          c.prefixlen === s.prefixlen
        if (!same && !contains(c, s)) continue
        if (!best || c.prefixlen > best.len) best = { p, len: c.prefixlen }
      }
      return best?.p ?? null
    }
    const roots = rows.filter((r) => r._depth === 0)
    return roots.length === 1 && (freeTotals[roots[0].id] ?? 0) > 0
      ? roots[0]
      : null
  }, [showFree, scope, pageRows, rows, freeTotals])
  const [planning, setPlanning] = useState(false)

  const violations = useViolationMap()
  // The PDF report of every prefix the list's filters match, on any page.
  const { allIds, total } = list
  const report = useObjectReport("prefix")
  const reportItem = reportExport(
    report.openReport,
    async () => ({
      ids: await allIds(),
      filters: q ? { search: q } : undefined,
      scope: "filtered",
    }),
    total === 0
  )

  // Built without the rail's selection, so a facet ticked leaves the rows be.
  const built = useMemo<ColumnDef<ListRow>[]>(
    () =>
      buildPrefixColumns<ListRow>({
        // The group banner names the VRF or the site, so the rows don't.
        omit: bySite ? ["site"] : ["vrf"],
        selection: true,
        nested: true,
        violations,
        monitoring,
        sla: { entries: sla.entries, frame: sla.frame },
        cfDefs,
        tagFilter: {
          activeSlugs: tagSelection,
          onToggle: (slug) => toggleValue("tags", slug),
        },
        vrfGroupColumn: !bySite,
        siteGroupColumn: bySite,
        actions: {
          editTo: "/prefixes/$id/edit",
          editParams: (p) => ({ id: p.id }),
          canEdit: (p) => objCan(p, "change", canEdit),
          onDelete: setDeleting,
          canDelete: (p) => objCan(p, "delete", canDelete),
        },
      }),
    [
      bySite,
      tagSelection,
      toggleValue,
      cfDefs,
      monitoring,
      violations,
      canEdit,
      canDelete,
      sla.entries,
      sla.frame,
    ]
  )
  const wired = useMemo(
    () => wireFacetColumns(built, selectedValues, toggleValue),
    [built, selectedValues, toggleValue]
  )
  const columns = useMemo<ColumnDef<ListRow>[]>(
    () =>
      withFreeCells(wired, {
        canAdd: canCreateIn,
        onExpand: (id) =>
          setExpandedIds((prev) => (prev.includes(id) ? prev : [...prev, id])),
      }),
    [wired, canCreateIn]
  )

  return (
    // The main prefixes page is just the prefix table. IPs live at their own
    // /ips list, and the space map is on each prefix's detail page.
    <>
      <ListPageShell
        title="Prefixes"
        count={query.data ? total : undefined}
        /* Filter rail - counted by the server - or the prefix tree. */
        rail={
          <TreeOrFilterRail
            rail={treeRail}
            filterRail={list.rail}
            activeFilters={list.activeCount}
          />
        }
        narrowRail={narrowTreeRail({
          rail: treeRail,
          filterRail: list.rail,
          activeFilters: list.activeCount,
        })}
        summary={treeRail.within ? <WithinChip rail={treeRail} /> : undefined}
        savedViews={list.savedViews}
        search={{
          value: q,
          onChange: setQ,
          placeholder: "Filter by CIDR, description…",
        }}
        add={
          canAdd && (
            <Button size="sm" asChild>
              <Link
                to="/prefixes/new"
                search={{
                  cidr: undefined,
                  vrf: undefined,
                  site: undefined,
                  location: undefined,
                }}
              >
                Add prefix
              </Link>
            </Button>
          )
        }
        actions={
          <>
            <AvailabilityFramePicker
              value={sla.frame}
              onChange={sla.setFrame}
            />
            <TableActions ioType="prefix" extraExports={[reportItem]} />
            {planTarget && canCreateIn(planTarget.id) && (
              <Button
                writes="POST /api/prefixes/{}/plan/"
                size="sm"
                variant="outline"
                onClick={() => setPlanning(true)}
              >
                <LayoutList className="h-3.5 w-3.5" /> Plan subnets…
              </Button>
            )}
          </>
        }
        query={query}
      >
        <DataTable
          key={bySite ? "site" : "vrf"}
          data={listRows}
          columns={columns}
          {...list.tableProps}
          groupBy={bySite ? "siteGroup" : "vrfName"}
          renderGroupHeader={
            bySite ? renderSiteGroupHeader : renderVrfGroupHeader
          }
          isPlaceholderRow={isFreeRow}
          onRowClick={(r) => {
            // A free block's whole row opens the form, like its Create.
            if (
              r._free &&
              r._free.kind !== "more" &&
              canCreateIn(r._free.parentId)
            )
              void navigate({ to: "/prefixes/new", search: createSearch(r) })
          }}
          rowClassName={(r) =>
            cn(
              r._free?.next && "bg-muted",
              r._free &&
                r._free.kind !== "more" &&
                canCreateIn(r._free.parentId) &&
                "cursor-pointer"
            )
          }
          onSelectedRowsChange={(picked) =>
            setSelectedRows(picked.filter((r) => !isFreeRow(r)))
          }
          selectedRows={selectedRows}
          initialColumnVisibility={{ vrfName: false, siteGroup: false }}
          tableId="prefixes"
        />
      </ListPageShell>

      {/* Delete confirm + bulk-action bar at root so the table can unmount
          safely without losing modal state mid-action. Add / edit are
          dedicated routes (see /prefixes/new and /prefixes/$id/edit). */}
      <PrefixDeleteDialog
        prefix={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
      {report.dialog}
      {planning && planTarget && (
        <PrefixPlanDialog
          prefix={planTarget}
          scope={scope}
          onOpenChange={setPlanning}
        />
      )}
      <PrefixBulkBar
        selected={selectedRows}
        onCleared={() => setSelectedRows([])}
      />
    </>
  )
}

function renderSiteGroupHeader({
  count,
  sampleRow,
}: {
  count: number
  sampleRow: Prefix
}) {
  return (
    <>
      <span className="text-[10px] tracking-wider text-muted-foreground uppercase">
        Site
      </span>
      <span className="text-xs tracking-normal text-foreground normal-case">
        {sampleRow.site?.name ?? "No site"}
      </span>
      <span className="ml-1 tracking-normal text-muted-foreground/70 normal-case">
        {count} {count === 1 ? "row" : "rows"}
      </span>
    </>
  )
}

// ─── Group header - VRF colour dot · name · RD · row count ──────────────

function renderVrfGroupHeader({
  value,
  count,
  sampleRow,
}: {
  value: unknown
  count: number
  sampleRow: Prefix
}) {
  const vrf = sampleRow.vrf
  const isGlobal = vrf === null
  return (
    <>
      <span className="text-[10px] tracking-wider text-muted-foreground uppercase">
        VRF
      </span>
      <ColorBadge
        name={isGlobal ? "Global" : vrf.name || String(value)}
        color={vrf?.color || undefined}
      />
      {vrf?.rd && (
        <span className="font-mono text-[10px] tracking-normal text-muted-foreground/80 normal-case">
          RD {vrf.rd}
        </span>
      )}
      <span className="ml-1 tracking-normal text-muted-foreground/70 normal-case">
        {count} {count === 1 ? "row" : "rows"}
      </span>
    </>
  )
}
