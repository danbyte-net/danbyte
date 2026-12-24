import { createFileRoute, Link } from "@tanstack/react-router"
import type { ReactNode } from "react"
import { useMemo } from "react"

import { useQuery } from "@tanstack/react-query"

import { toSetting } from "@/lib/settings-catalog"
import { api } from "@/lib/api"
import type {
  VulnException,
  VulnMatch,
  VulnRecordRow,
  VulnSummary,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  useListSearch,
  useSearchWriter,
  useUrlSearch,
  useUrlSet,
} from "@/lib/url-filters"
import { Button } from "@/components/ui/button"
import { versionOnlyText } from "@/components/vulnerabilities/badges"
import { useServerList } from "@/lib/server-list"
import type { ServerFacetExtra } from "@/components/table-filters"
import {
  useUrlTableFilters,
  wireFacetColumns,
} from "@/components/table-filters"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { Loading } from "@/components/loading"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { buildVulnerabilityRecordColumns } from "@/components/columns/vulnerability-columns"
import { buildVulnerabilityMatchColumns } from "@/components/columns/vulnerability-match-columns"
import { useVulnSettings } from "@/components/vulnerabilities/use-vuln-settings"
import { EXCEPTIONS_ENDPOINT } from "@/components/vulnerabilities/exception-dialog"
import { useExceptionTable } from "@/components/vulnerabilities/exceptions-table"
import { SuggestMappingsButton } from "@/components/vulnerabilities/suggest-mappings"

// Vulnerabilities (#451): every record matched in the tenant, one row each,
// or "By object" - one row per match (record × host × install). Both page,
// sort and facet on the server (vulnerabilities/list_api.py); the rail, the
// search box, the sort and the page live in the URL, so a link from the
// dashboard widget (`?priority=fix_first`, `?kev=yes`, `?first_seen=7d`)
// opens the filtered list.

export const Route = createFileRoute("/vulnerabilities/")({
  component: VulnerabilitiesPage,
})

type View = "records" | "objects" | "exceptions"

const VIEWS = [
  { value: "records", label: "Records" },
  { value: "objects", label: "By object" },
  { value: "exceptions", label: "Exceptions" },
] as const

const viewOf = (v: unknown): View =>
  v === "objects" || v === "exceptions" ? v : "records"

/** Facets the server counts that no column carries. */
export const VULN_EXTRA_FACETS: ServerFacetExtra[] = [
  { id: "first_seen", label: "First seen", kind: "enum" },
  { id: "epss", label: "EPSS", kind: "range" },
  { id: "site", label: "Site", kind: "enum" },
  { id: "platform", label: "Platform", kind: "enum" },
  { id: "application", label: "Application", kind: "enum" },
]

/** Among the records, those a banner's version alone suggests. */
const RECORD_EXTRA_FACETS: ServerFacetExtra[] = [
  { id: "confidence", label: "Confidence", kind: "enum" },
  ...VULN_EXTRA_FACETS,
]

export const RECORD_FACETS = ["priority", "severity", "kev", "excepted"]
export const MATCH_FACETS = [
  "priority",
  "severity",
  "kev",
  "confidence",
  "via",
  "excepted",
]

function VulnerabilitiesPage() {
  const settings = useVulnSettings()
  const search = useListSearch()
  const write = useSearchWriter()
  const view: View = viewOf(search.view)
  if (settings.isLoading) return <Loading />
  if (!settings.enabled)
    return <FeatureOff canManage={!!settings.data?.can_manage} />
  // The rail's facets mean the same in both views, so they stay; the page
  // and the sort start over.
  const viewSwitch = (
    <>
      <SuggestMappingsButton />
      <SegmentedTabs<View>
        value={view}
        onValueChange={(v) =>
          write((prev) =>
            // Exceptions filter on other things: their rail starts clean,
            // and so does the one they go back to.
            v === "exceptions" || view === "exceptions"
              ? { view: v === "records" ? undefined : v }
              : {
                  ...prev,
                  view: v === "objects" ? v : undefined,
                  page: undefined,
                  ordering: undefined,
                }
          )
        }
        items={VIEWS}
      />
    </>
  )
  if (view === "exceptions") return <ExceptionsView viewSwitch={viewSwitch} />
  return view === "objects" ? (
    <MatchesView viewSwitch={viewSwitch} />
  ) : (
    <RecordsView viewSwitch={viewSwitch} />
  )
}

function FeatureOff({ canManage }: { canManage: boolean }) {
  return (
    <ListPageShell title="Vulnerabilities">
      <EmptyState title="Vulnerability data is off">
        {canManage ? (
          <>
            Turn it on in{" "}
            <Link {...toSetting("lifecycle.vulnerabilities")} className="link">
              Settings → Vulnerabilities & lifecycle → Vulnerability data
            </Link>
            .
          </>
        ) : (
          "An administrator turns it on."
        )}
      </EmptyState>
    </ListPageShell>
  )
}

/** What the list leaves out: found by a banner's version alone. */
function VersionOnlyLine({ records = false }: { records?: boolean }) {
  const [confidence, setConfidence] = useUrlSet("confidence")
  const q = useQuery({
    queryKey: ["vulnerability-summary"],
    queryFn: () => api<VulnSummary>("/api/vulnerabilities/summary/"),
    staleTime: 60_000,
  })
  const n = records ? q.data?.version_only_records : q.data?.version_only
  if (!n || confidence.size > 0) return null
  return (
    <div className="mb-2 flex items-center gap-2 text-xs">
      <span className="num">{versionOnlyText(n)}</span>
      <Button
        size="xs"
        variant="outline"
        onClick={() => setConfidence(new Set(["banner"]))}
      >
        Show
      </Button>
    </div>
  )
}

function RecordsView({ viewSwitch }: { viewSwitch: ReactNode }) {
  const [q, setQ] = useUrlSearch()
  const facetColumns = useMemo(() => buildVulnerabilityRecordColumns(), [])
  const list = useServerList<VulnRecordRow>({
    endpoint: "/api/vulnerabilities/",
    queryKey: "vulnerabilities",
    columns: facetColumns,
    facets: RECORD_FACETS,
    extraFacets: RECORD_EXTRA_FACETS,
    savedViews: "vulnerability",
  })
  const { selectedValues, toggleValue } = list
  const columns = useMemo(
    () => wireFacetColumns(facetColumns, selectedValues, toggleValue),
    [facetColumns, selectedValues, toggleValue]
  )
  return (
    <ListPageShell
      title="Vulnerabilities"
      count={list.query.data ? list.total : undefined}
      rail={list.rail}
      savedViews={list.savedViews}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by id, summary…",
      }}
      actions={viewSwitch}
      query={list.query}
    >
      <VersionOnlyLine records />
      {list.total === 0 && list.activeCount === 0 && !q ? (
        <NothingMatched />
      ) : (
        <DataTable
          data={list.rows}
          columns={columns}
          {...list.tableProps}
          flexColumn="summary"
          tableId="vulnerabilities"
          exportName="vulnerabilities"
          exportTitle="Vulnerabilities"
        />
      )}
    </ListPageShell>
  )
}

function MatchesView({ viewSwitch }: { viewSwitch: ReactNode }) {
  const [q, setQ] = useUrlSearch()
  const facetColumns = useMemo(() => buildVulnerabilityMatchColumns(), [])
  const list = useServerList<VulnMatch>({
    endpoint: "/api/vulnerabilities/matches/",
    queryKey: "vulnerability-matches",
    columns: facetColumns,
    facets: MATCH_FACETS,
    extraFacets: VULN_EXTRA_FACETS,
    savedViews: "vulnerabilitymatch",
  })
  const { selectedValues, toggleValue } = list
  const columns = useMemo(
    () => wireFacetColumns(facetColumns, selectedValues, toggleValue),
    [facetColumns, selectedValues, toggleValue]
  )
  return (
    <ListPageShell
      title="Vulnerabilities"
      count={list.query.data ? list.total : undefined}
      rail={list.rail}
      savedViews={list.savedViews}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by id, summary…",
      }}
      actions={viewSwitch}
      query={list.query}
    >
      <VersionOnlyLine />
      {list.total === 0 && list.activeCount === 0 && !q ? (
        <NothingMatched />
      ) : (
        <DataTable
          data={list.rows}
          columns={columns}
          {...list.tableProps}
          flexColumn="summary"
          tableId="vulnerability-matches"
          exportName="vulnerability-matches"
          exportTitle="Vulnerabilities by object"
        />
      )}
    </ListPageShell>
  )
}

function ExceptionsView({ viewSwitch }: { viewSwitch: ReactNode }) {
  const [q, setQ] = useUrlSearch()
  const query = useQuery({
    queryKey: ["vulnerability-exceptions", "list", q],
    queryFn: () =>
      apiAll<VulnException>(
        `${EXCEPTIONS_ENDPOINT}?${new URLSearchParams(q ? { q } : {}).toString()}`
      ),
  })
  const rows = query.data?.results ?? []
  const { columns, selected, setSelected, overlays } = useExceptionTable({})
  const { rail, filteredRows, snapshot, restore, activeCount, ...rest } =
    useUrlTableFilters(columns, rows)
  return (
    <ListPageShell
      title="Vulnerabilities"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "vulnerabilityexception",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by id, reason, owner…",
      }}
      actions={viewSwitch}
      query={query}
    >
      {rows.length === 0 && activeCount === 0 && !q ? (
        <EmptyState title="No exceptions">
          Add one from a record&apos;s Affected tab or an object&apos;s
          Vulnerabilities tab.
        </EmptyState>
      ) : (
        <DataTable
          data={filteredRows}
          columns={rest.columns}
          onSelectedRowsChange={setSelected}
          selectedRows={selected}
          flexColumn="reason"
          tableId="vulnerability-exceptions"
          exportName="vulnerability-exceptions"
          exportTitle="Vulnerability exceptions"
        />
      )}
      {overlays}
    </ListPageShell>
  )
}

function NothingMatched() {
  return (
    <EmptyState title="No known vulnerabilities">
      Nothing you can see matches the vulnerability data.
      <div className="mt-3 flex justify-center">
        <SuggestMappingsButton />
      </div>
    </EmptyState>
  )
}
