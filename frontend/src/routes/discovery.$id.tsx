import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Play, Plus } from "lucide-react"
import { useMemo, useState } from "react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  InventoryProfile,
  InventoryRun,
  Paginated,
  PendingHostKey,
} from "@/lib/api"
import { proven, toastUnlessCancelled } from "@/lib/prove"
import { objCan, useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { TimeCell } from "@/components/cells/time-ago"
import { DataTable } from "@/components/data-table"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmptyState } from "@/components/empty-state"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import {
  buildInventoryRunColumns,
  LastRuns,
  runsOnLabel,
  scheduleLabel,
} from "@/components/columns/inventory-columns"
import {
  AUTO_ACCEPT_LABELS,
  AUTO_MAP_LABELS,
} from "@/components/discovery/auto-accept"
import { PROFILE_KINDS } from "@/components/discovery/profile-kinds"
import { ProfileDialog } from "@/components/discovery/profile-dialog"
import { ProfileDeleteDialog } from "@/components/discovery/profile-delete-dialog"
import {
  ScopeHostsPanel,
  scopeHostsQuery,
} from "@/components/discovery/scope-hosts-panel"
import {
  FindingsPanel,
  ObservedServicesPanel,
} from "@/components/discovery/findings-panel"
import { HostKeysPanel } from "@/components/discovery/host-keys-panel"
import { RunNowDialog } from "@/components/discovery/run-now-dialog"
import { isRunActive, useDiscoveryStatus } from "@/components/discovery/status"

// One discovery profile (#451 B2, B3): Overview (scope, schedule, recorded
// authorisation), Addresses and Hosts (the scope as it resolves now for each
// kind, nothing contacted), Findings, Open ports, Host keys (presented keys
// waiting for review), Runs, then Journal and Change log.

const OBJECT_TYPE = "discovery.inventoryprofile"
type Tab =
  | "overview"
  | "addresses"
  | "hosts"
  | "findings"
  | "services"
  | "keys"
  | "runs"
  | "journal"
  | "history"
const TABS: readonly Tab[] = [
  "overview",
  "addresses",
  "hosts",
  "findings",
  "services",
  "keys",
  "runs",
  "journal",
  "history",
]

export const Route = createFileRoute("/discovery/$id")({
  component: ProfileDetail,
})

function ProfileDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["discovery", "profile", id],
    queryFn: () => api<InventoryProfile>(`/api/discovery/profiles/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body profile={q.data} />
}

function useRuns(id: string) {
  return useQuery({
    queryKey: ["discovery", "runs", id],
    queryFn: () =>
      api<Paginated<InventoryRun>>(
        `/api/discovery/runs/?profile=${id}&page_size=200`
      ),
    refetchInterval: (q) =>
      q.state.data?.results.some((r) => isRunActive(r.status)) ? 3000 : false,
  })
}

const keysUrl = (id: string) => `/api/discovery/profiles/${id}/host-keys/`

const profileKeysQuery = (id: string) => ({
  queryKey: ["discovery", "profile", id, "host-keys"],
  queryFn: () => api<{ results: PendingHostKey[]; count: number }>(keysUrl(id)),
})

function useProfileCount(
  what: "findings" | "services",
  id: string,
  enabled: boolean
) {
  return useQuery({
    queryKey: ["discovery", what, "profile-count", id],
    queryFn: () =>
      api<{ count: number }>(
        `/api/discovery/${what}/?profile=${id}&page_size=1`
      ),
    enabled,
  }).data?.count
}

function Body({ profile: p }: { profile: InventoryProfile }) {
  const [tab, setTab] = useUrlTab<Tab>("overview", "tab", TABS)
  const { canDo } = useMe()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [editing, setEditing] = useState<boolean | "software">(false)
  const [deleting, setDeleting] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const status = useDiscoveryStatus()
  const runs = useRuns(p.id)
  const canScan = canDo("inventoryprofile", "scan")
  const busy = (runs.data?.results ?? []).some((r) => isRunActive(r.status))
  const scan = p.kinds.includes("service_scan")
  const reads = p.kinds.includes("inventory")
  const change = objCan(p, "change", canDo("inventoryprofile", "change"))
  const addresses = useQuery({
    ...scopeHostsQuery(p.id, "service_scan"),
    enabled: scan,
  })
  const hosts = useQuery({
    ...scopeHostsQuery(p.id, "inventory"),
    enabled: reads,
  })
  const seesIps = canDo("ipaddress", "view")
  const findings = useProfileCount(
    "findings",
    p.id,
    seesIps || canDo("installedsoftware", "view")
  )
  const services = useProfileCount("services", p.id, scan && seesIps)
  const keys = useQuery({ ...profileKeysQuery(p.id), enabled: reads })

  const run = useMutation({
    mutationFn: (acceptNewHostKeys: boolean) =>
      proven(() =>
        api<{ runs: InventoryRun[] }>(`/api/discovery/profiles/${p.id}/run/`, {
          method: "POST",
          body: JSON.stringify({ accept_new_host_keys: acceptNewHostKeys }),
        })
      ),
    onSuccess: ({ runs: queued }) => {
      toast.success(
        queued.length === 1 ? "Run queued" : `${queued.length} runs queued`
      )
      setConfirming(false)
      qc.invalidateQueries({ queryKey: ["discovery", "runs", p.id] })
      qc.invalidateQueries({ queryKey: ["discovery", "profile", p.id] })
      setTab("runs")
    },
    onError: toastUnlessCancelled,
  })

  return (
    <DetailShell
      backTo="/monitoring"
      backLabel="Monitoring"
      crumbs={
        <Link to="/discovery" className="hover:text-foreground">
          Discovery
        </Link>
      }
      title={p.name}
      edit={change && <EditButton onClick={() => setEditing(true)} />}
      actions={
        <>
          {canScan && (
            <Button
              writes="POST /api/discovery/profiles/{}/run/"
              size="sm"
              disabled={run.isPending || busy || !!p.blocked_reason}
              onClick={() => setConfirming(true)}
            >
              <Play className="h-3.5 w-3.5" />
              {run.isPending || busy ? "Running…" : "Run now"}
            </Button>
          )}
        </>
      }
      remove={
        objCan(p, "delete", canDo("inventoryprofile", "delete")) && (
          <DeleteButton onClick={() => setDeleting(true)} />
        )
      }
      hero={
        <DetailHero
          title={p.name}
          badges={
            <>
              <Badge variant={p.enabled ? "success" : "secondary"}>
                {p.enabled ? "Enabled" : "Disabled"}
              </Badge>
              {!p.authorised && <Badge variant="warning">Not authorised</Badge>}
            </>
          }
          subtitle={p.blocked_reason || p.description || undefined}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(scan
          ? [
              {
                value: "addresses" as const,
                label: "Addresses",
                count: addresses.data?.count,
              },
            ]
          : []),
        ...(reads
          ? [
              {
                value: "hosts" as const,
                label: "Hosts",
                count: hosts.data?.count,
              },
            ]
          : []),
        { value: "findings", label: "Findings", count: findings },
        ...(scan
          ? [
              {
                value: "services" as const,
                label: "Open ports",
                count: services,
              },
            ]
          : []),
        ...(reads
          ? [
              {
                value: "keys" as const,
                label: "Host keys",
                count: keys.data?.count,
              },
            ]
          : []),
        { value: "runs", label: "Runs", count: runs.data?.count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <Overview
          profile={p}
          onAddSoftware={change ? () => setEditing("software") : undefined}
        />
      </DetailTab>
      <DetailTab value="addresses">
        <ScopeHostsPanel id={p.id} kind="service_scan" />
      </DetailTab>
      <DetailTab value="hosts">
        <ScopeHostsPanel id={p.id} kind="inventory" />
      </DetailTab>
      <DetailTab value="findings">
        <FindingsPanel scope={{ profile: p.id }} />
      </DetailTab>
      {scan && (
        <DetailTab value="services">
          <ObservedServicesPanel scope={{ profile: p.id }} />
        </DetailTab>
      )}
      <DetailTab value="keys">
        <HostKeysPanel
          endpoint={keysUrl(p.id)}
          queryKey={profileKeysQuery(p.id).queryKey}
        />
      </DetailTab>
      <DetailTab value="runs">
        <Runs id={p.id} kinds={p.kinds} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType={OBJECT_TYPE} objectId={p.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType={OBJECT_TYPE} objectId={p.id} />
      </DetailTab>
      <ProfileDialog
        open={!!editing}
        onOpenChange={setEditing}
        profile={p}
        addSoftware={editing === "software"}
      />
      <RunNowDialog
        open={confirming}
        onOpenChange={setConfirming}
        profileName={p.name}
        firstUseAllowed={reads && !!status.data?.first_use_keys_allowed}
        canAcceptKeys={canDo("sshhostkey", "change")}
        pending={run.isPending}
        onRun={(accept) => run.mutate(accept)}
      />
      <ProfileDeleteDialog
        profile={deleting ? p : null}
        onOpenChange={(o) => !o && setDeleting(false)}
        onDeleted={() => nav({ to: "/discovery" })}
      />
    </DetailShell>
  )
}

function names(rows: { id: string; name: string }[]) {
  return rows.length ? (
    <span className="flex flex-wrap gap-1">
      {rows.map((r) => (
        <Badge key={r.id} variant="secondary" className="font-mono">
          {r.name}
        </Badge>
      ))}
    </span>
  ) : (
    dash
  )
}

function Overview({
  profile: p,
  onAddSoftware,
}: {
  profile: InventoryProfile
  /** Turns on the reading of software; absent without the right to. */
  onAddSoftware?: () => void
}) {
  const scope: KvRow[] = [
    { label: "Sites", value: names(p.scope.sites) },
    { label: "Prefixes", value: names(p.scope.prefixes) },
    { label: "Devices", value: names(p.scope.devices) },
    { label: "Virtual machines", value: names(p.scope.virtual_machines) },
    { label: "Regions", value: names(p.scope.regions) },
    { label: "VRFs", value: names(p.scope.vrfs) },
    { label: "Platforms", value: names(p.scope.platforms) },
    { label: "Device types", value: names(p.scope.device_types) },
    { label: "Device roles", value: names(p.scope.device_roles) },
    ...(p.scope.hidden
      ? [
          {
            label: "Other sites",
            value: <span className="text-muted-foreground">Hidden</span>,
          },
        ]
      : []),
    {
      label: "Whole tenant",
      value: p.scope.global ? <Badge variant="warning">Yes</Badge> : dash,
    },
  ]
  const login: KvRow[] = [
    {
      label: "Pinned",
      value: p.shared_credential ? p.shared_credential.name : dash,
    },
  ]
  const scan = p.kinds.includes("service_scan")
  const reads = p.kinds.includes("inventory")
  const schedule: KvRow[] = [
    { label: "Runs on", value: runsOnLabel(p) },
    ...(p.runs_on === "server"
      ? [
          {
            label: "Use the public address",
            value: p.use_public_address ? "Yes" : "No",
          },
        ]
      : []),
    { label: "Schedule", value: scheduleLabel(p) },
    {
      label: "Accept automatically",
      value: (
        <span>
          {AUTO_ACCEPT_LABELS[p.accepts]}
          {p.accept_note && (
            <span className="block text-xs text-amber-600 dark:text-amber-400">
              {p.accept_note}
            </span>
          )}
        </span>
      ),
    },
    {
      label: "Next run",
      value: p.next_run_at ? <TimeCell iso={p.next_run_at} /> : null,
    },
    ...(p.accepts !== "off"
      ? [{ label: "Map software", value: AUTO_MAP_LABELS[p.maps] }]
      : []),
    {
      label: "Follow neighbours",
      value: p.follow_neighbours ? "Allowed" : "Not allowed",
    },
    ...(scan
      ? [
          {
            label: "Ports",
            value: p.ports.length ? (
              <span className="font-mono text-xs">{p.ports.join(", ")}</span>
            ) : (
              "Default list"
            ),
          },
          {
            label: "Engine",
            value:
              p.scan_engine === "nmap"
                ? `nmap, version probes ${p.nmap_version_intensity}, -T${p.nmap_timing}`
                : "Built-in",
          },
          {
            label: "Connects per second",
            value: (
              <span className="num">
                {Math.min(p.connects_per_second, p.rate_cap)}
              </span>
            ),
          },
        ]
      : []),
    {
      label: "Hosts at once",
      value: <span className="num">{p.max_concurrency}</span>,
    },
    ...(reads
      ? [
          {
            label: "Per-host timeout",
            value: <span className="num">{p.timeout_seconds} s</span>,
          },
        ]
      : []),
    {
      label: "Last run",
      value: <LastRuns runs={p.last_runs} />,
    },
  ]
  const does: KvRow[] = PROFILE_KINDS.filter((k) =>
    p.kinds.includes(k.value)
  ).map((k) => ({
    label: k.label,
    value: <span className="text-xs text-muted-foreground">{k.does}</span>,
  }))
  const auth: KvRow[] = [
    {
      label: "Statement",
      value: p.authorisation ? (
        <span className="whitespace-pre-line">{p.authorisation}</span>
      ) : (
        dash
      ),
    },
    {
      label: "Recorded by",
      value: p.authorised ? (
        p.authorised_by_name || dash
      ) : (
        <Badge variant="warning">Not authorised</Badge>
      ),
    },
    {
      label: "Recorded",
      value: p.authorised_at ? <TimeCell iso={p.authorised_at} /> : dash,
    },
  ]
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="grid min-w-0 content-start gap-6">
        <KvCard title="Scope" rows={scope} />
        <KvCard title="Authorisation" rows={auth} />
      </div>
      <div className="grid min-w-0 content-start gap-6">
        <div className="space-y-2">
          <KvCard title="What it does" rows={does} />
          {!reads && onAddSoftware && (
            <Button size="sm" variant="outline" onClick={onAddSoftware}>
              <Plus className="h-3.5 w-3.5" /> Also read installed software
            </Button>
          )}
        </div>
        <KvCard title="Schedule" rows={schedule} />
        {reads && <KvCard title="Credential" rows={login} />}
      </div>
    </div>
  )
}

function Runs({ id, kinds }: { id: string; kinds: InventoryProfile["kinds"] }) {
  const runs = useRuns(id)
  const columns = useMemo(
    () =>
      buildInventoryRunColumns({
        omit: [
          "profile",
          ...(kinds.length > 1 ? [] : (["kind"] as const)),
          ...(kinds.includes("inventory") ? [] : (["packages"] as const)),
          ...(kinds.includes("service_scan") ? [] : (["services"] as const)),
        ],
      }),
    [kinds]
  )
  if (runs.isLoading) return <Loading />
  if (runs.isError) return <QueryError error={runs.error} />
  const data = runs.data?.results ?? []
  if (data.length === 0) return <EmptyState title="No runs yet" />
  return (
    <DataTable
      data={data}
      total={runs.data?.count}
      columns={columns}
      flexColumn="run"
      tableId="inventory-runs"
      autoColumns={false}
    />
  )
}
