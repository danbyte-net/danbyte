import { createFileRoute, Link } from "@tanstack/react-router"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { useEffect, useMemo, useRef } from "react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  InventoryHostResult,
  InventoryRun,
  Paginated,
  PendingHostKey,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { useListCount } from "@/lib/use-list-count"
import { useMe } from "@/lib/use-me"
import { FilterPanelScope } from "@/components/filter-panel"
import { Button } from "@/components/ui/button"
import { TimeCell } from "@/components/cells/time-ago"
import { DataTable } from "@/components/data-table"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { useUrlTableFilters } from "@/components/table-filters"
import { useUrlTab } from "@/lib/use-url-tab"
import { buildInventoryHostResultColumns } from "@/components/columns/inventory-columns"
import { HostKeysPanel } from "@/components/discovery/host-keys-panel"
import {
  FindingsPanel,
  ObservedServicesPanel,
} from "@/components/discovery/findings-panel"
import {
  engineLabel,
  HOST_STATUS_LABELS,
  isRunActive,
  RunStatusBadge,
} from "@/components/discovery/status"
import { fmtDuration } from "@/components/columns/job-columns"
import { AdvisoryNote } from "@/components/discovery/advisory-note"

// One discovery run (#451 B2): an Overview of what it did (status, counts
// by reason, where it ran, who started it, the authorisation it ran
// under), then a row per host it considered - read, refused, or left alone
// and why - and the host keys its hosts presented that wait for review.
// Hosts you may not view are not listed.

type Tab = "overview" | "hosts" | "findings" | "services" | "keys"
const TABS: readonly Tab[] = [
  "overview",
  "hosts",
  "findings",
  "services",
  "keys",
]

export const Route = createFileRoute("/discovery/runs/$runId")({
  component: RunDetail,
})

function RunDetail() {
  const { runId } = Route.useParams()
  const q = useQuery({
    queryKey: ["discovery", "run", runId],
    queryFn: () => api<InventoryRun>(`/api/discovery/runs/${runId}/`),
    refetchInterval: (query) =>
      query.state.data && isRunActive(query.state.data.status) ? 3000 : false,
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body run={q.data} />
}

function n(r: InventoryRun, k: string) {
  return <span className="num">{r.counts[k] ?? 0}</span>
}

const keysUrl = (id: string) => `/api/discovery/runs/${id}/host-keys/`

const runKeysQuery = (id: string) => ({
  queryKey: ["discovery", "run", id, "host-keys"],
  queryFn: () => api<{ results: PendingHostKey[]; count: number }>(keysUrl(id)),
})

function Body({ run: r }: { run: InventoryRun }) {
  const [tab, setTab] = useUrlTab<Tab>("overview", "tab", TABS)
  const hosts = useQuery({
    queryKey: ["discovery", "run", r.id, "hosts", r.status, r.counts.hosts],
    placeholderData: keepPreviousData,
    queryFn: () =>
      apiAll<InventoryHostResult>(`/api/discovery/runs/${r.id}/hosts/`),
  })
  const qc = useQueryClient()
  // A run that just ended has brought what the other tabs list.
  const active = isRunActive(r.status)
  const wasActive = useRef(active)
  useEffect(() => {
    if (wasActive.current && !active)
      for (const key of [
        ["findings"],
        ["services"],
        ["run", r.id, "host-keys"],
      ])
        void qc.invalidateQueries({ queryKey: ["discovery", ...key] })
    wasActive.current = active
  }, [active, qc, r.id])
  const { canDo } = useMe()
  const canScan = canDo("inventoryprofile", "scan")
  const scan = r.kind === "service_scan"
  const follow = r.kind === "follow"
  const seesIps = canDo("ipaddress", "view")
  const findings = useListCount(
    ["discovery", "findings", "run", r.id],
    `/api/discovery/findings/?run=${r.id}`,
    !follow && (seesIps || canDo("installedsoftware", "view"))
  )
  const services = useListCount(
    ["discovery", "services", "run", r.id],
    `/api/discovery/services/?run=${r.id}`,
    scan && seesIps
  )
  const keys = useQuery({ ...runKeysQuery(r.id), enabled: !follow })
  const cancel = useMutation({
    mutationFn: () =>
      api<InventoryRun>(`/api/discovery/runs/${r.id}/cancel/`, {
        method: "POST",
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["discovery"] })
      toast.success("Run cancelled")
    },
    onError: (e) => apiErrorToast(e),
  })
  const title =
    r.kind === "follow" ? "Following neighbours" : `Run of ${r.profile.name}`
  const seconds =
    r.started_at && r.finished_at
      ? (Date.parse(r.finished_at) - Date.parse(r.started_at)) / 1000
      : null
  const rows: KvRow[] = [
    { label: "Status", value: <RunStatusBadge status={r.status} /> },
    {
      label: "Profile",
      value: (
        <Link
          to="/discovery/$id"
          params={{ id: r.profile.id }}
          className="link"
        >
          {r.profile.name}
        </Link>
      ),
    },
    {
      label: "Started by",
      value: r.trigger === "schedule" ? "Schedule" : r.started_by_name || dash,
    },
    {
      label: "Ran on",
      value:
        r.outstanding && r.status === "running"
          ? `${engineLabel(r.engine)}, ${r.outstanding} hosts to go`
          : engineLabel(r.engine),
    },
    { label: "Queued", value: <TimeCell iso={r.created_at} /> },
    {
      label: "Finished",
      value: r.finished_at ? <TimeCell iso={r.finished_at} /> : dash,
    },
    {
      label: "Duration",
      value:
        seconds != null ? (
          <span className="num">{fmtDuration(seconds)}</span>
        ) : (
          dash
        ),
    },
    {
      label: "Authorisation",
      value: r.authorisation ? (
        <span className="text-sm whitespace-pre-wrap">
          {r.authorisation}
          {r.authorised_by_name && (
            <span className="text-muted-foreground">
              {" "}
              · {r.authorised_by_name}
            </span>
          )}
        </span>
      ) : (
        dash
      ),
    },
  ]
  // Hosts by the reason they were not read, as the summary line counts them.
  const reasons: KvRow[] = Object.entries(HOST_STATUS_LABELS)
    .filter(([k]) => k !== "ok" && k !== "ready" && (r.counts[k] ?? 0) > 0)
    .map(([k, label]) => ({ label, value: n(r, k) }))
  const counts: KvRow[] = follow
    ? [
        { label: "Devices", value: n(r, "hosts") },
        { label: "Read", value: n(r, "ok") },
        { label: "Neighbours found", value: n(r, "found") },
        {
          label: "Contacted",
          value: (
            <span className="num">
              {r.counts.contacted ?? 0} of at most {r.options?.limit}
            </span>
          ),
        },
        {
          label: "Step",
          value: (
            <span className="num">
              {r.counts.step ?? 0} of {r.options?.steps}
            </span>
          ),
        },
        ...((r.counts.hidden ?? 0) > 0
          ? [{ label: "Out of view", value: n(r, "hidden") }]
          : []),
      ]
    : scan
      ? [
          { label: "Addresses", value: n(r, "hosts") },
          { label: "Scanned", value: n(r, "ok") },
          { label: "Open ports", value: n(r, "services") },
          { label: "New", value: n(r, "new") },
          { label: "Closed since", value: n(r, "gone") },
          { label: "Connections", value: n(r, "connects") },
          { label: "Ports per address", value: n(r, "ports") },
          { label: "Connects per second", value: n(r, "rate") },
          { label: "Addresses at once", value: n(r, "hosts_parallel") },
        ]
      : [
          { label: "Hosts", value: n(r, "hosts") },
          { label: "Read", value: n(r, "ok") },
          { label: "Packages", value: n(r, "packages") },
          { label: "Changed hosts", value: n(r, "changed") },
          // Read, but OSV has no advisories for their distribution.
          ...((r.counts.no_advisory_source ?? 0) > 0
            ? [
                {
                  label: "No advisory source",
                  value: n(r, "no_advisory_source"),
                },
              ]
            : []),
        ]
  // What its profile accepted without a person, to look through and take back.
  if (r.counts.accepted != null)
    counts.push({
      label: "Accepted automatically",
      value: r.counts.accepted ? (
        <Link
          to="/discovery/runs/$runId"
          params={{ runId: r.id }}
          search={{ tab: "findings", view: "accepted" }}
          className="link num"
        >
          {r.counts.accepted.toLocaleString()}
        </Link>
      ) : (
        <span className="num">0</span>
      ),
    })
  const errors: KvRow[] = r.errors.map((e, i) => ({
    label: `${i + 1}`,
    value: <span className="text-sm">{e}</span>,
  }))
  return (
    <DetailShell
      backTo="/discovery/$id"
      backParams={{ id: r.profile.id }}
      backLabel={r.profile.name}
      title={title}
      hero={
        <DetailHero
          title={title}
          badges={<RunStatusBadge status={r.status} />}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        {
          value: "hosts",
          label: scan ? "Addresses" : follow ? "Devices" : "Hosts",
          count: hosts.data?.count,
        },
        ...(follow
          ? []
          : [
              {
                value: "findings" as const,
                label: "Findings",
                count: findings,
              },
            ]),
        ...(scan
          ? [
              {
                value: "services" as const,
                label: "Open ports",
                count: services,
              },
            ]
          : []),
        ...(follow
          ? []
          : [
              {
                value: "keys" as const,
                label: "Host keys",
                count: keys.data?.count,
              },
            ]),
      ]}
      actions={
        <>
          {follow && (r.counts.found ?? 0) > 0 && (
            <Button size="sm" variant="outline" asChild>
              <Link to="/neighbours">Open neighbours</Link>
            </Button>
          )}
          {follow && canScan && isRunActive(r.status) && (
            <Button
              writes="POST /api/discovery/runs/{}/cancel/"
              size="sm"
              variant="outline"
              disabled={cancel.isPending}
              onClick={() => cancel.mutate()}
            >
              {cancel.isPending ? "Cancelling…" : "Cancel run"}
            </Button>
          )}
        </>
      }
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <div className="space-y-6">
          <Summary run={r} onKeys={() => setTab("keys")} />
          <div className="grid gap-6 lg:grid-cols-2">
            <KvCard title="Run" rows={rows} />
            <div className="grid min-w-0 content-start gap-6">
              <KvCard title="Counts" rows={counts} />
              {reasons.length > 0 && (
                <KvCard
                  title={scan ? "Not scanned" : "Not read"}
                  rows={reasons}
                />
              )}
              {errors.length > 0 && <KvCard title="Messages" rows={errors} />}
            </div>
          </div>
        </div>
      </DetailTab>
      <DetailTab value="hosts">
        <div className="space-y-3">
          <Summary run={r} onKeys={() => setTab("keys")} />
          <Hosts query={hosts} scan={scan} follow={follow} />
        </div>
      </DetailTab>
      {!follow && (
        <DetailTab value="findings">
          <FindingsPanel scope={{ run: r.id }} />
        </DetailTab>
      )}
      {scan && (
        <DetailTab value="services">
          <ObservedServicesPanel scope={{ run: r.id }} />
        </DetailTab>
      )}
      <DetailTab value="keys">
        <HostKeysPanel
          endpoint={keysUrl(r.id)}
          queryKey={runKeysQuery(r.id).queryKey}
        />
      </DetailTab>
    </DetailShell>
  )
}

/** The run in one line by reason, with the way out when nothing was read
 * for want of a login or an accepted key. */
function Summary({
  run: r,
  onKeys,
}: {
  run: InventoryRun
  onKeys: () => void
}) {
  if (!r.summary || isRunActive(r.status)) return null
  const noCred = (r.counts.no_credential ?? 0) > 0
  const noKey = (r.counts.host_key_refused ?? 0) > 0
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-border bg-card px-3 py-2 text-sm">
      <span>{r.summary}</span>
      {noCred && (
        <Link to="/device-access" className="link">
          Shared logins
        </Link>
      )}
      {noKey && (
        <button type="button" className="link" onClick={onKeys}>
          Review host keys
        </button>
      )}
      <AdvisoryNote value={r.advisories} />
    </div>
  )
}

function Hosts({
  query,
  scan,
  follow,
}: {
  query: ReturnType<typeof useQuery<Paginated<InventoryHostResult>>>
  scan: boolean
  follow: boolean
}) {
  const columns = useMemo(
    () => buildInventoryHostResultColumns({ scan, follow }),
    [scan, follow]
  )
  const rows = useMemo(() => query.data?.results ?? [], [query.data])
  const {
    rail,
    filteredRows,
    columns: wired,
  } = useUrlTableFilters(columns, rows)
  if (query.isLoading) return <Loading />
  if (query.isError) return <QueryError error={query.error} />
  return (
    <FilterPanelScope rail={rail} inTable>
      <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
        {rail}
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
          <DataTable
            data={filteredRows}
            total={query.data?.count}
            columns={wired}
            flexColumn="message"
            tableId="inventory-run-hosts"
            searchable
            searchPlaceholder={follow ? "Search devices…" : "Search hosts…"}
            autoColumns={false}
          />
        </div>
      </div>
    </FilterPanelScope>
  )
}
