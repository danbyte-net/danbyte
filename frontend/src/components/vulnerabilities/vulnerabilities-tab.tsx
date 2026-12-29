import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { ShieldOff } from "lucide-react"

import { Link } from "@tanstack/react-router"
import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { api } from "@/lib/api"
import type { Paginated, VulnComparison, VulnMatch } from "@/lib/api"
import { useListCount } from "@/lib/use-list-count"
import { useUrlSet } from "@/lib/url-filters"
import { FilterPanelScope } from "@/components/filter-panel"
import { DataTable, selectionColumn } from "@/components/data-table"
import { Button } from "@/components/ui/button"
import { actionsColumn } from "@/components/columns/actions-column"
import {
  ExceptionDialog,
  useExceptionPerms,
} from "@/components/vulnerabilities/exception-dialog"
import { NotCompared } from "@/components/vulnerabilities/not-compared"
import { versionOnlyText } from "@/components/vulnerabilities/badges"
import { EmptyState } from "@/components/empty-state"
import { FacetGroup } from "@/components/filter-rail"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildVulnerabilityMatchColumns } from "@/components/columns/vulnerability-match-columns"
import type { VulnMatchColumnId } from "@/components/columns/vulnerability-match-columns"

// The Vulnerabilities tab on a device, VM, platform or application (#451):
// the object's matches with priority, severity, KEV, EPSS and confidence -
// and, with `kind="record"`, a record page's Affected tab (every host and
// install it matched, resolved history one tick away).
// Filters live in the URL (`?vstatus=`, `?priority=`, `?severity=`, `?kev=`,
// `?confidence=`). The page shows the tab only while the feature is on.

export type VulnSubject =
  "device" | "virtual_machine" | "platform" | "application" | "record"

const PATH: Record<Exclude<VulnSubject, "record">, string> = {
  device: "devices",
  virtual_machine: "virtual-machines",
  platform: "platforms",
  application: "applications",
}

/** Named, or the server leaves out those by a banner's version alone. */
const EVERY = "exact,range,partial,banner"

/** Every match row of the object, open and resolved. */
export function matchesUrl(kind: VulnSubject, id: string): string {
  if (kind === "record")
    return `/api/vulnerabilities/matches/?cve=${encodeURIComponent(id)}&status=all&excepted=all&confidence=${EVERY}&page_size=1000`
  return `/api/${PATH[kind]}/${id}/vulnerabilities/?status=all&excepted=all&confidence=${EVERY}&page_size=500`
}

/** The rows the tab opens on: the open matches, less those that a banner's
 * version alone gives (`statusOf`). */
export function useOpenMatchCount(
  kind: Exclude<VulnSubject, "record">,
  id: string,
  enabled: boolean
) {
  return useListCount(
    ["vulnerabilities", kind, id],
    `/api/${PATH[kind]}/${id}/vulnerabilities/?status=open&excepted=all&confidence=exact,range,partial`,
    enabled
  )
}

const OMIT: Record<VulnSubject, VulnMatchColumnId[]> = {
  device: ["host"],
  virtual_machine: ["host"],
  platform: ["application", "via"],
  application: ["via"],
  // One record: its own facts are the page's Overview.
  record: ["record", "priority", "severity", "score", "kev", "epss", "summary"],
}

const TABLE_ID: Record<VulnSubject, string> = {
  device: "device-vulnerabilities",
  virtual_machine: "vm-vulnerabilities",
  platform: "platform-vulnerabilities",
  application: "application-vulnerabilities",
  record: "vulnerability-affected",
}

/** The search params the tab writes, for a route's `validateSearch`. */
export const VULN_TAB_PARAMS = [
  "vstatus",
  "priority",
  "severity",
  "kev",
  "confidence",
  "via",
  "excepted",
  // One inventoried package's matches (the Packages tab's CVEs badge).
  "vpackage",
] as const

/** Keep the tab's filter params through a route's `validateSearch`. */
export function vulnTabSearch(
  s: Record<string, unknown>
): Partial<Record<(typeof VULN_TAB_PARAMS)[number], string>> {
  const out: Partial<Record<(typeof VULN_TAB_PARAMS)[number], string>> = {}
  for (const k of VULN_TAB_PARAMS) {
    const v = s[k]
    if (typeof v === "string" && v) out[k] = v
  }
  return out
}

const STATUS_LABELS = {
  open: "Open",
  version: "Possible",
  resolved: "Resolved",
} as const
type MatchStatus = keyof typeof STATUS_LABELS

/** Where a match stands: one by a banner's version alone is not known to be
 * open, so it has a place of its own. */
export const statusOf = (r: VulnMatch): MatchStatus =>
  r.resolved_at ? "resolved" : r.confidence === "banner" ? "version" : "open"

/** Nothing ticked reads as Open: history is one tick away. */
export function effectiveStatus(param: Set<string>): Set<MatchStatus> {
  const s = new Set(
    [...param].filter((v): v is MatchStatus => Object.hasOwn(STATUS_LABELS, v))
  )
  return s.size ? s : new Set<MatchStatus>(["open"])
}

export function VulnerabilitiesTab({
  kind,
  id,
}: {
  kind: VulnSubject
  id: string
}) {
  const q = useQuery({
    queryKey: ["vulnerabilities", kind, id],
    queryFn: () =>
      api<
        Paginated<VulnMatch> & {
          advisories_missing?: string[]
        } & Partial<VulnComparison>
      >(matchesUrl(kind, id)),
  })
  const [statusParam, setStatusParam] = useUrlSet("vstatus")
  const status = useMemo(() => effectiveStatus(statusParam), [statusParam])
  const [pkgParam, setPkgParam] = useUrlSet("vpackage")
  const all = q.data?.results
  const missing = q.data?.advisories_missing
  const { canManageDeployment } = useMe()
  const rows = useMemo(
    () =>
      (all ?? []).filter(
        (r) =>
          status.has(statusOf(r)) &&
          (pkgParam.size === 0 ||
            (!!r.host_package && pkgParam.has(r.host_package.id)))
      ),
    [all, status, pkgParam]
  )
  const { canAdd } = useExceptionPerms()
  const [selected, setSelected] = useState<VulnMatch[]>([])
  const [excepting, setExcepting] = useState<VulnMatch[] | null>(null)
  const columns = useMemo(
    () => [
      ...(canAdd ? [selectionColumn<VulnMatch>()] : []),
      ...buildVulnerabilityMatchColumns({
        omit: OMIT[kind],
        showResolved: status.has("resolved"),
      }),
      ...(canAdd
        ? [
            actionsColumn<VulnMatch>({
              extra: (r) =>
                r.resolved_at ? null : (
                  <Button
                    writes="POST /api/vulnerability-exceptions/"
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                    title="Add exception"
                    onClick={() => setExcepting([r])}
                  >
                    <ShieldOff className="h-3.5 w-3.5" />
                    <span className="sr-only">Add exception</span>
                  </Button>
                ),
            }),
          ]
        : []),
    ],
    [kind, status, canAdd]
  )
  const openSelected = selected.filter((r) => !r.resolved_at)
  const counts = useMemo(() => {
    const c = { open: 0, version: 0, resolved: 0 }
    for (const r of all ?? []) c[statusOf(r)]++
    return c
  }, [all])

  // The package narrowing, while one is in the URL: untick to see all.
  const packageNames = useMemo(() => {
    const m = new Map<string, { name: string; count: number }>()
    for (const r of all ?? []) {
      const p = r.host_package
      if (!p || !pkgParam.has(p.id)) continue
      const have = m.get(p.id) ?? { name: p.name, count: 0 }
      have.count++
      m.set(p.id, have)
    }
    return m
  }, [all, pkgParam])
  const packageFacet =
    pkgParam.size > 0 ? (
      <FacetGroup
        label="Package"
        facetId="vpackage"
        options={[...pkgParam].map((v) => ({
          value: v,
          label: packageNames.get(v)?.name ?? "Package",
          count: packageNames.get(v)?.count ?? 0,
        }))}
        selected={pkgParam}
        onToggle={(v) => {
          const next = new Set<string>(pkgParam)
          next.delete(v)
          setPkgParam(next)
        }}
      />
    ) : null
  const statusFacet = (
    <FacetGroup
      label="Status"
      facetId="vstatus"
      options={(Object.keys(STATUS_LABELS) as MatchStatus[]).map((v) => ({
        value: v,
        label: STATUS_LABELS[v],
        count: counts[v],
      }))}
      selected={status}
      onToggle={(v) => {
        const next = new Set<string>(status)
        if (next.has(v)) next.delete(v)
        else next.add(v)
        // Open alone is the default: keep it out of the URL.
        setStatusParam(next.size === 1 && next.has("open") ? new Set() : next)
      }}
    />
  )
  const {
    rail,
    columns: wired,
    filteredRows,
  } = useUrlTableFilters(columns, rows, {
    railExtras: (
      <>
        {statusFacet}
        {packageFacet}
      </>
    ),
    extrasOn: {
      active: [statusParam, pkgParam].filter((s) => s.size > 0).length,
      onClear: () => {
        setStatusParam(new Set())
        setPkgParam(new Set())
      },
    },
  })

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const doubts = (q.data?.not_compared ?? []).map((n) => (
    <NotCompared key={n.mapping} value={n} scheme={n.scheme} name={n.name} />
  ))
  if ((all ?? []).length === 0 && doubts.length > 0)
    return (
      <EmptyState title="Not everything could be compared">
        No match so far, but that doesn't mean there are none.
        <div className="mt-3 grid justify-items-center gap-1.5 text-left">
          {doubts}
        </div>
      </EmptyState>
    )
  if ((all ?? []).length === 0 && q.data?.compared === false)
    return (
      <EmptyState title="Nothing to compare yet">
        {kind === "platform" || kind === "application"
          ? "Map it to a product under Vulnerability data on its overview."
          : "Neither its platform nor its software is mapped to a product with a known version."}
      </EmptyState>
    )
  if ((all ?? []).length === 0)
    return kind === "record" ? (
      <EmptyState title="Nothing affected">
        Nothing you can see in this tenant runs an affected version.
      </EmptyState>
    ) : (
      <EmptyState title="No known vulnerabilities">
        Nothing in the vulnerability data matches{" "}
        {kind === "platform" || kind === "application"
          ? "its mapped products"
          : "its software"}
        .
      </EmptyState>
    )

  return (
    <FilterPanelScope rail={rail} inTable>
      <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
        {rail}
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
          {doubts}
          {counts.version > 0 && !status.has("version") && (
            <div className="flex items-center gap-2 text-xs">
              <span className="num">{versionOnlyText(counts.version)}</span>
              <Button
                size="xs"
                variant="outline"
                onClick={() => setStatusParam(new Set(["version"]))}
              >
                Show
              </Button>
            </div>
          )}
          {counts.version > 0 && !!missing?.length && (
            <p className="text-xs text-muted-foreground">
              {missing.join(" and ")} advisories aren't loaded, so what is fixed
              there is still listed by version.{" "}
              {canManageDeployment && (
                <Link
                  {...toSetting("lifecycle.vulnerabilities")}
                  className="link text-foreground"
                >
                  Vulnerability data
                </Link>
              )}
            </p>
          )}
          {canAdd && openSelected.length > 0 && (
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted-foreground">
                {openSelected.length} selected
              </span>
              <Button
                writes="POST /api/vulnerability-exceptions/"
                size="sm"
                onClick={() => setExcepting(openSelected)}
              >
                Add exception
              </Button>
            </div>
          )}
          <DataTable
            onSelectedRowsChange={setSelected}
            selectedRows={selected}
            tableId={TABLE_ID[kind]}
            data={filteredRows}
            columns={wired}
            flexColumn={kind === "record" ? "host" : "summary"}
            searchable
            searchPlaceholder={
              kind === "record" ? "Search hosts…" : "Search records…"
            }
            exportName={TABLE_ID[kind]}
            autoColumns={false}
          />
        </div>
        <ExceptionDialog
          open={!!excepting}
          onOpenChange={(o) => !o && setExcepting(null)}
          matches={excepting ?? []}
          kind={kind}
        />
      </div>
    </FilterPanelScope>
  )
}
