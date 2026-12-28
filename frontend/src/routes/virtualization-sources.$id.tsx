import { createFileRoute, Link } from "@tanstack/react-router"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { Copy, Download, Plug, RefreshCw } from "lucide-react"
import { toast } from "sonner"

import {
  api,
  type Device,
  type DnsZone,
  type Paginated,
  type VirtPlacementRule,
  type VirtualMachine,
  type VirtualizationSource,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { copyWithToast } from "@/lib/clipboard"
import { RowActions } from "@/components/row-actions"
import { buildDeviceColumns } from "@/components/columns/device-columns"
import { buildVmColumns } from "@/components/columns/vm-columns"
import { FormSelect, FormText, FormCombobox } from "@/components/forms"
import { InfoTip } from "@/components/ui/info-tip"
import { KvCard, dash, type KvRow } from "@/components/kv-card"
import { QueryError } from "@/components/query-error"
import { TimeCell } from "@/components/cells/time-ago"
import { SyncStatusBadge } from "@/components/integrations/sync-status-badge"
import { EditButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { useUrlTab } from "@/lib/use-url-tab"
import { VirtChangesPanel } from "@/components/integrations/virt-changes-dialog"
import {
  AzureNetworks,
  azureNetworksQuery,
} from "@/components/integrations/azure-networks"
import { AzureDnsPanel } from "@/components/integrations/dns-panel"
import { AzureSubscriptions } from "@/components/integrations/azure-subscriptions"
import { DatalixServices } from "@/components/integrations/datalix-services"
import { VirtPlaces } from "@/components/integrations/virt-places"
import {
  ProviderSyncLine,
  SyncChanges,
  syncStateText,
} from "@/components/integrations/virt-sync-state"
import { PatternField } from "@/components/integrations/pattern-field"
import { NetworkPlanPanel } from "@/components/integrations/network-plan-panel"
import { SourceDialog } from "./virtualization-sources.index"

export const Route = createFileRoute("/virtualization-sources/$id")({
  component: SourceDetailPage,
})

const SCOPES = [
  { value: "datacenter", label: "Datacenter" },
  { value: "cluster", label: "Cluster" },
  { value: "folder", label: "Folder" },
  { value: "host", label: "Host" },
  { value: "ip", label: "IP address" },
]

/** The same levels, as Azure names them. It shows no hosts. */
const AZURE_SCOPES = [
  { value: "datacenter", label: "Region" },
  { value: "cluster", label: "Subscription" },
  { value: "folder", label: "Resource group" },
  { value: "ip", label: "IP address" },
]

// The pattern means something different per scope, so the placeholder should
// too - a glob over names is not a subnet.
const PATTERN_HINT: Record<string, string> = {
  ip: "10.0.9.0/24  ·  192.168.110.*",
}

/** Which Cloud Director API the last pass spoke, against the window this
 * release was tested in.
 *
 * The version is negotiated rather than configured, so "what did it agree
 * on?" is a question only the page can answer - and an appliance ahead of
 * Danbyte still syncs, which is worth saying rather than hiding.
 */
function ApiVersion({ source }: { source: VirtualizationSource }) {
  const used = source.api_version_used
  const tested = source.api_version_tested
  const pinned = source.api_version
  if (!used) {
    return (
      <span className="text-muted-foreground">
        {pinned ? `${pinned}, not yet used` : "Negotiated on first sync"}
      </span>
    )
  }
  const num = (v: string) => {
    const [maj, min] = v.split(".")
    return Number(maj || 0) * 1000 + Number(min || 0)
  }
  const ahead = num(used) > num(tested)
  return (
    <span className="flex items-center gap-2">
      <Badge variant={ahead ? "warning" : "success"}>{used}</Badge>
      <span className="text-xs text-muted-foreground">
        {ahead ? `newer than the tested ${tested}` : `tested to ${tested}`}
        {pinned ? " · pinned" : ""}
      </span>
    </span>
  )
}

function SourceDetailPage() {
  const { id } = Route.useParams()
  const [tab, setTab] = useUrlTab<
    | "overview"
    | "services"
    | "networks"
    | "dns"
    | "review"
    | "vms"
    | "hosts"
    | "plan"
    | "placement"
    | "skipped"
    | "log"
  >("overview")

  const query = useQuery({
    queryKey: ["virtualization-source", id],
    queryFn: () =>
      api<VirtualizationSource>(`/api/virtualization-sources/${id}/`),
    refetchInterval: (q) => (q.state.data?.syncing ? 1500 : false),
  })
  const ruleCount = useQuery({
    queryKey: ["virt-placement-rules", id],
    queryFn: () =>
      apiAll<VirtPlacementRule>(`/api/virt-placement-rules/?source=${id}`),
  })
  const vms = useQuery({
    queryKey: ["source-vms", id],
    queryFn: () =>
      api<Paginated<VirtualMachine>>(
        `/api/virtual-machines/?virt_source=${id}&page_size=1`
      ),
  })
  const vmCount = vms.data?.count ?? 0
  const hosts = useQuery({
    queryKey: ["source-hosts", id],
    queryFn: () =>
      api<Paginated<Device>>(`/api/devices/?virt_source=${id}&page_size=1`),
  })
  const hostCount = hosts.data?.count ?? 0
  const isAzure = query.data?.kind === "azure"
  const networks = useQuery({ ...azureNetworksQuery(id), enabled: isAzure })
  const zones = useQuery({
    queryKey: ["dns-zones", "count", id],
    queryFn: () =>
      api<Paginated<DnsZone>>(`/api/dns-zones/?source=${id}&page_size=1`),
    enabled: isAzure,
  })
  const qc = useQueryClient()
  const { canDo } = useMe()
  const [editing, setEditing] = useState(false)

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["virtualization-source", id] })
    qc.invalidateQueries({ queryKey: ["source-vms", id] })
    qc.invalidateQueries({ queryKey: ["source-vms-list", id] })
  }
  // A background run that just ended has changed what the tabs show.
  const syncedAt = query.data?.last_sync_at
  const seenSync = useRef(syncedAt)
  useEffect(() => {
    const before = seenSync.current
    seenSync.current = syncedAt
    if (before === undefined || before === syncedAt) return
    for (const key of [
      "source-vms",
      "source-vms-list",
      "source-hosts",
      "source-hosts-list",
      "virt-changes",
      "datalix-services",
      "azure-subscriptions",
      "azure-networks",
      "dns-zones",
      "dns-zone",
      "dns-drifts",
      "dns-records",
    ])
      void qc.invalidateQueries({ queryKey: [key] })
  }, [syncedAt, qc])
  const syncNow = useMutation({
    mutationFn: () =>
      api<{
        ok: boolean
        queued?: boolean
        state?: "queued" | "waiting" | "running"
        vms?: number
        interfaces?: number
        ips?: number
        ips_skipped?: number
        hosts?: number
        error?: string
      }>(`/api/virtualization-sources/${id}/sync/`, {
        method: "POST",
        body: "{}",
      }),
    onSuccess: (r) => {
      if (!r.ok) {
        toast.error(r.error || "Sync failed")
      } else if (r.queued) {
        if (r.state === "running")
          toast.info("A sync is running. Another one follows it.")
        else toast.success("Sync asked for")
      } else {
        let base = `Synced: ${r.vms ?? 0} VMs, ${r.interfaces ?? 0} interfaces, ${r.ips ?? 0} IPs`
        if (r.hosts) base += `, ${r.hosts} host${r.hosts === 1 ? "" : "s"}`
        const unplaced = r.ips_skipped ?? 0
        if (unplaced)
          toast.warning(
            `${base} · ${unplaced} address${unplaced === 1 ? "" : "es"} unplaced`
          )
        else toast.success(base)
      }
      refresh()
    },
    onError: (e) => apiErrorToast(e),
  })
  const readDns = useMutation({
    mutationFn: () =>
      api(`/api/virtualization-sources/${id}/`, {
        method: "PATCH",
        body: JSON.stringify({ sync_dns: true }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["integrations-enabled"] })
      refresh()
      syncNow.mutate()
    },
    onError: (e) => apiErrorToast(e),
  })
  const test = useMutation({
    mutationFn: () =>
      api<{
        ok: boolean
        product?: string
        version?: string
        nodes?: number
        online_nodes?: number
        vms?: number
        detail?: string
        error?: string
      }>(`/api/virtualization-sources/${id}/test/`, {
        method: "POST",
        body: "{}",
      }),
    onSuccess: (r) => {
      if (!r.ok) return toast.error(r.error || "Probe failed")
      const name = [r.product, r.version].filter(Boolean).join(" ")
      // Cloud Director exposes no hypervisor hosts to an org account, so a
      // "0/0 nodes online" line would report a problem that is not one.
      const parts = r.nodes ? [`${r.online_nodes}/${r.nodes} nodes online`] : []
      if (r.vms !== undefined) parts.push(`${r.vms} VMs`)
      const summary = parts.length ? `, ${parts.join(", ")}` : ""
      toast.success(`Connected - ${name}${summary}`, {
        description: r.detail || undefined,
      })
      void qc.invalidateQueries({ queryKey: ["datalix-services", id] })
      void qc.invalidateQueries({ queryKey: ["azure-subscriptions", id] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const source = query.data
  if (query.isError) return <QueryError error={query.error} />
  if (!source) return <p className="text-sm text-muted-foreground">Loading…</p>

  const skipped = source.last_sync_skipped ?? []
  // Only Cloud Director serves a tested-version figure, and it is the only
  // kind whose rows below differ - so it doubles as the flag for both.
  const cloudDirector = !!source.api_version_tested
  const datalix = source.kind === "datalix"
  const azure = source.kind === "azure"
  // Both are read in the background, and only what somebody chose.
  const provider = datalix || azure
  const syncing = syncNow.isPending || !!source.syncing
  // What is going on and what has to be answered, above every tab that a
  // person may be waiting on.
  const notice = (
    <>
      {provider && (
        <ProviderSyncLine source={source} onLog={() => setTab("log")} />
      )}
      <VirtPlaces source={source} />
    </>
  )
  const rows: KvRow[] = [
    { label: "Platform", value: source.kind_display },
    {
      label: "API",
      value: (
        <span className="font-mono text-xs">
          https://{source.host}:{source.port}
        </span>
      ),
    },
    ...(cloudDirector
      ? [{ label: "API version", value: <ApiVersion source={source} /> }]
      : []),
    ...(datalix
      ? [{ label: "Site", value: source.site_name || "Asked per data center" }]
      : []),
    ...(azure
      ? [
          { label: "Directory ID", value: mono(source.directory_id) },
          { label: "Application ID", value: mono(source.client_id) },
          { label: "Site", value: source.site_name || "Asked for each region" },
          {
            label: "Virtual networks",
            value: source.vrf_per_network
              ? "A VRF for each"
              : "One VRF for all",
          },
        ]
      : []),
    { label: "Mode", value: source.sync_mode },
    {
      label: "Address VRF",
      value: source.vrf_name || (azure ? "Global" : dash),
    },
    {
      label: "Poll interval",
      value: `${source.poll_interval_minutes} min`,
    },
    {
      label: "Last sync",
      value: source.last_sync_at ? (
        <span className="flex items-center gap-2">
          <SyncStatusBadge
            status={source.last_sync_status}
            error={source.last_sync_error}
            skipped={skipped}
          />
          <TimeCell iso={source.last_sync_at} />
          {!provider && source.last_sync_status !== "failed" && (
            <SyncChanges source={source} onLog={() => setTab("log")} />
          )}
        </span>
      ) : (
        dash
      ),
    },
  ]
  if (source.resting)
    rows.push({
      label: "Next try",
      value: (
        <span className="flex items-center gap-2">
          <TimeCell iso={source.resting.until} />
          <InfoTip>
            It failed {source.resting.times} times in a row, so it is tried less
            often. Sync now does not wait.
          </InfoTip>
        </span>
      ),
    })
  // Cloud Director exposes neither per-VM disks nor the hosts underneath, so
  // those two rows would report a setting that cannot act.
  const counts = source.last_sync_counts
  const imports: KvRow[] = azure
    ? [
        { label: "Subscriptions", value: source.services_chosen },
        { label: "Virtual networks", value: "As prefixes" },
        {
          label: "Virtual machines",
          value: "With interfaces, disks and addresses",
        },
        {
          label: "Public addresses",
          value: source.sync_nat ? "With NAT rules" : "Without NAT rules",
        },
        { label: "DNS zones", value: source.sync_dns ? "Read" : "Not read" },
        { label: "Resource groups", value: "As VM groups" },
        { label: "Deleted in Azure", value: "Kept and flagged" },
        {
          label: "Left out",
          value: (
            <span className="flex items-center gap-2">
              {leftOut(counts) || "Nothing in the last sync"}
              <InfoTip>
                VMs that a scale set makes come and go by themselves, so they
                are only counted. The same is true for address blocks on a
                network card.
              </InfoTip>
            </span>
          ),
        },
      ]
    : datalix
      ? [
          { label: "Servers in Danbyte", value: source.services_chosen },
          { label: "KVM servers", value: "As virtual machines" },
          { label: "Dedicated servers", value: "As devices" },
          { label: "Assigned networks", value: "As prefixes" },
          { label: "Cancelled servers", value: "Kept and flagged" },
        ]
      : [
          ...(cloudDirector
            ? []
            : [{ label: "Disks", value: source.sync_disks ? "Yes" : "No" }]),
          {
            label: "Switches & networks",
            value: source.sync_networks ? "Yes" : "No",
          },
          ...(source.kind === "proxmox"
            ? [
                {
                  label: "Cables from VNets",
                  value: source.cables_from_vnets ? "Yes" : "No",
                },
                { label: "VNet zone", value: source.vnet_zone || dash },
                {
                  label: "VNet names",
                  value: source.vnet_name_pattern ? (
                    <span className="font-mono">
                      {source.vnet_name_pattern}
                    </span>
                  ) : (
                    dash
                  ),
                },
                { label: "VNet tags", value: source.vnet_tag_range || dash },
              ]
            : []),
          ...(cloudDirector
            ? []
            : [
                {
                  label: "Hosts as devices",
                  value: source.sync_hosts ? "Yes" : "No",
                },
              ]),
          { label: "Platforms", value: source.sync_platforms ? "Yes" : "No" },
          {
            label: "VM groups",
            value: source.sync_vm_groups
              ? cloudDirector
                ? "vApps"
                : source.kind === "vcenter"
                  ? "Folders"
                  : "Pools"
              : "No",
          },
          ...(cloudDirector
            ? [
                {
                  label: "External addresses",
                  value: source.sync_nat ? "As NAT rules" : "No",
                },
                {
                  label: "vApp templates",
                  value: source.sync_templates ? "Imported" : "Skipped",
                },
              ]
            : []),
          {
            label: "Interface MTU",
            value: source.sync_vm_interface_mtu ? "Yes" : "No",
          },
          {
            label: "Powered-off VMs",
            value: source.skip_offline_vms ? "Skipped" : "Synced",
          },
          {
            label: "Delete removed VMs",
            value: source.auto_prune
              ? source.auto_prune_after_days === 0
                ? "On the next sync"
                : `After ${source.auto_prune_after_days} days missing`
              : "No - kept and flagged",
          },
          ...(source.kind === "vcenter"
            ? [
                {
                  label: "Host hardware",
                  value: source.sync_host_hardware ? "Yes" : "No",
                } satisfies KvRow,
              ]
            : []),
        ]

  return (
    <DetailShell
      backTo="/virtualization-sources"
      backLabel="Virtualization sources"
      title={source.name}
      edit={
        canDo("virtualizationsource", "change") && (
          <EditButton onClick={() => setEditing(true)} />
        )
      }
      actions={
        <>
          <Button
            writes="POST /api/virtualization-sources/{}/test/"
            variant="outline"
            size="sm"
            disabled={test.isPending}
            onClick={() => test.mutate()}
          >
            <Plug className="h-3.5 w-3.5" />
            {test.isPending ? "Testing…" : "Test"}
          </Button>
          {canDo("virtualizationsource", "change") && (
            <Button
              writes="POST /api/virtualization-sources/{}/sync/"
              size="sm"
              disabled={syncing || (provider && !source.enabled)}
              onClick={() => syncNow.mutate()}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`}
              />
              {provider && !source.enabled
                ? "Source is off"
                : syncStateText(source.syncing) ||
                  (syncing ? "Syncing…" : "Sync now")}
            </Button>
          )}
          {provider && canDo("virtualizationsource", "change") && (
            <Button variant="outline" size="sm" asChild>
              <a
                href={`/api/virtualization-sources/${id}/diagnostics/`}
                download
              >
                <Download className="h-3.5 w-3.5" /> Download diagnostics
              </a>
            </Button>
          )}
        </>
      }
      hero={
        <DetailHero
          title={source.name}
          badges={
            <>
              <SyncStatusBadge
                status={source.last_sync_status}
                error={source.last_sync_error}
                skipped={skipped}
              />
            </>
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(datalix
          ? [
              {
                value: "services",
                label: "Services",
                count: source.services_chosen || undefined,
                found: source.services_new,
              },
            ]
          : []),
        ...(azure
          ? [
              {
                value: "services",
                label: "Subscriptions",
                count: source.services_chosen || undefined,
                found: source.services_new,
              },
              {
                value: "networks",
                label: "Networks",
                count: networks.data?.length,
              },
              { value: "dns", label: "DNS zones", count: zones.data?.count },
            ]
          : []),
        {
          value: "review",
          label: "Review",
          count: source.pending_count || undefined,
        },
        { value: "vms", label: "Virtual machines", count: vmCount },
        ...(azure
          ? []
          : [
              {
                value: "hosts",
                label: datalix ? "Devices" : "Hosts",
                count: hostCount,
              },
            ]),
        ...(source.kind === "proxmox"
          ? [{ value: "plan", label: "Network plan" }]
          : []),
        {
          value: "placement",
          label: "Placement",
          count: ruleCount.data?.count || undefined,
        },
        { value: "skipped", label: "Skipped", count: skipped.length },
        { value: "log", label: "Sync log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <div className="space-y-4">
          {notice}
          <div className="grid gap-6 lg:grid-cols-2">
            <KvCard title="Connection" rows={rows} />
            <KvCard title="What it imports" rows={imports} />
          </div>
        </div>
      </DetailTab>

      {datalix && (
        <DetailTab value="services">
          <div className="space-y-4">
            {notice}
            <DatalixServices
              source={source}
              onReview={() => setTab("review")}
              onChosen={() => {
                toast.success("Saved")
                setTab(source.sync_mode === "auto" ? "vms" : "review")
              }}
            />
          </div>
        </DetailTab>
      )}

      {azure && (
        <DetailTab value="services">
          <div className="space-y-4">
            {notice}
            <AzureSubscriptions
              source={source}
              onChosen={() => {
                toast.success("Saved")
                setTab(source.sync_mode === "auto" ? "networks" : "review")
              }}
            />
          </div>
        </DetailTab>
      )}
      {azure && (
        <DetailTab value="networks">
          <div className="space-y-4">
            {notice}
            <AzureNetworks
              sourceId={source.id}
              onReview={() => setTab("review")}
            />
          </div>
        </DetailTab>
      )}

      {azure && (
        <DetailTab value="dns">
          <div className="space-y-4">
            {notice}
            <AzureDnsPanel
              source={source}
              onTurnOn={
                canDo("virtualizationsource", "change")
                  ? () => readDns.mutate()
                  : undefined
              }
              writes="PATCH /api/virtualization-sources/{}/"
              busy={readDns.isPending}
            />
          </div>
        </DetailTab>
      )}

      <DetailTab value="vms">
        <div className="space-y-4">
          {notice}
          <SourceVms sourceId={source.id} />
        </div>
      </DetailTab>

      <DetailTab value="review">
        <div className="space-y-4">
          {notice}
          <p className="text-xs text-muted-foreground">
            Danbyte only reads from{" "}
            {azure ? "Azure" : datalix ? "Datalix" : "a hypervisor"} - accepting
            a change writes to the Danbyte inventory, never to {source.name}.
          </p>
          <VirtChangesPanel source={source} />
        </div>
      </DetailTab>

      <DetailTab value="hosts">
        <SourceHosts sourceId={id} datalix={datalix} />
      </DetailTab>

      {source.kind === "proxmox" && (
        <DetailTab value="plan">
          <NetworkPlanPanel source={source} />
        </DetailTab>
      )}

      <DetailTab value="placement">
        <PlacementRules source={source} />
      </DetailTab>

      <DetailTab value="skipped">
        <SkippedList items={skipped} />
      </DetailTab>

      <DetailTab value="log">
        {source.last_sync_log ? (
          <SyncLogTable text={source.last_sync_log} />
        ) : (
          <EmptyState title="No sync log yet">
            The log of a run appears here after the next sync completes.
          </EmptyState>
        )}
      </DetailTab>

      {editing && (
        <SourceDialog
          source={source}
          onOpenChange={(o) => {
            setEditing(o)
            if (!o) refresh()
          }}
        />
      )}
    </DetailShell>
  )
}

const mono = (text: string) => <span className="font-mono text-xs">{text}</span>

/** What Azure has that the last sync only counted. */
function leftOut(c: VirtualizationSource["last_sync_counts"]): string {
  const n = (count: number | undefined, one: string) =>
    count ? [`${count} ${one}${count === 1 ? "" : "s"}`] : []
  return [
    ...n(c.scale_sets, "scale set"),
    ...n(c.scale_set_vms, "scale set VM"),
    ...n(c.address_blocks, "address block"),
  ].join(", ")
}

/** The VMs this source is syncing.
 *
 * Answers "what does this connection actually see?" without making the
 * operator go to the VM list and work out which rows came from where. */
const VM_PAGE = 500

function SourceVms({ sourceId }: { sourceId: string }) {
  const { humanIds } = useMe()
  const query = useQuery({
    queryKey: ["source-vms-list", sourceId],
    queryFn: () =>
      api<Paginated<VirtualMachine>>(
        `/api/virtual-machines/?virt_source=${sourceId}&page_size=${VM_PAGE}`
      ),
  })
  // The full column set, not a cut-down one: this tab answers "what does this
  // connection actually see", which is a VM list that happens to be filtered -
  // so it gets the same columns, facets and column preferences as the real one.
  const columns = useMemo(
    () => buildVmColumns<VirtualMachine>({ humanIds }),
    [humanIds]
  )
  if (query.isError) return <QueryError error={query.error} />
  const rows = query.data?.results ?? []
  if (!query.isLoading && rows.length === 0)
    return (
      <EmptyState title="No virtual machines yet.">
        They appear after the first successful sync. In review mode, changes
        wait in the review inbox until you accept them.
      </EmptyState>
    )
  // `total` makes the table say when the list is capped - never let a cap
  // look like the whole truth, and a search box say it covers only the first
  // page.
  return (
    <DataTable
      data={rows}
      total={query.data?.count}
      columns={columns}
      tableId="source-vms"
      flexColumn="name"
      embedded
      searchable
      searchPlaceholder="Search virtual machines…"
    />
  )
}

/** The physical hosts behind this source.
 *
 * There is no foreign key from a Device to a source - the link is that the
 * source syncs VMs onto them, or into a cluster they belong to. Ticking
 * "Create hosts as devices" is what puts them here in the first place. */
function SourceHosts({
  sourceId,
  datalix,
}: {
  sourceId: string
  datalix: boolean
}) {
  const { humanIds } = useMe()
  const query = useQuery({
    queryKey: ["source-hosts-list", sourceId],
    queryFn: () =>
      api<Paginated<Device>>(
        `/api/devices/?virt_source=${sourceId}&page_size=200`
      ),
  })
  const columns = useMemo(
    () =>
      buildDeviceColumns<Device>({
        humanIds,
        include: [
          "numid",
          "name",
          "status",
          "type",
          "manufacturer",
          "serial",
          "site",
          "platform",
        ],
      }),
    [humanIds]
  )
  if (query.isError) return <QueryError error={query.error} />
  const rows = query.data?.results ?? []
  if (!query.isLoading && rows.length === 0 && datalix)
    return (
      <EmptyState title="No devices yet.">
        Dedicated servers appear here once you accept them.
      </EmptyState>
    )
  if (!query.isLoading && rows.length === 0)
    return (
      <EmptyState title="No hosts linked yet.">
        Hosts appear once they exist as devices - either create them yourself
        with names matching what the hypervisor reports, or tick{" "}
        <span className="font-medium">Create hosts as devices</span> on this
        source.
      </EmptyState>
    )
  return (
    <DataTable
      data={rows}
      total={query.data?.count}
      columns={columns}
      tableId="source-hosts"
      flexColumn="name"
      embedded
      searchable
      searchPlaceholder={datalix ? "Search devices…" : "Search hosts…"}
    />
  )
}

/** What the last run saw but couldn't record.
 *
 * Not errors and not drift - the sync succeeded. These are things with nowhere
 * to go: an address with no containing prefix, a host with no matching site.
 * Each line names its own fix, so this reads as a to-do list. */
type LogRow = {
  raw: string
  time: string
  date: string
  level: string
  message: string
}

const LOG_LINE = /^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d),\d+ (\w+) (.*)$/

const LOG_COLUMNS: ColumnDef<LogRow>[] = [
  {
    id: "time",
    accessorFn: (r) => `${r.date} ${r.time}`,
    header: "Time",
    cell: ({ row }) => (
      <span
        className="font-mono text-[11px] text-muted-foreground"
        title={row.original.date}
      >
        {row.original.time}
      </span>
    ),
  },
  {
    id: "level",
    accessorKey: "level",
    header: "Level",
    cell: ({ row }) =>
      row.original.level && row.original.level !== "INFO" ? (
        <Badge
          variant={row.original.level === "WARNING" ? "warning" : "destructive"}
          className="text-[10px]"
        >
          {row.original.level.toLowerCase()}
        </Badge>
      ) : null,
  },
  {
    id: "message",
    accessorKey: "message",
    header: "Message",
    cell: ({ row }) => (
      <span className="font-mono text-[11px] break-all whitespace-normal">
        {row.original.message}
      </span>
    ),
  },
  {
    id: "copy",
    header: "",
    enableSorting: false,
    cell: ({ row }) => (
      <Button
        size="xs"
        variant="ghost"
        title="Copy line"
        onClick={() => {
          void copyWithToast(row.original.raw, "Line copied")
        }}
      >
        <Copy className="h-3.5 w-3.5" />
      </Button>
    ),
  },
]

/** The captured sync log - newest first, exportable like any other table,
 * one-click copy per line. */
function SyncLogTable({ text }: { text: string }) {
  const rows: LogRow[] = text
    .split("\n")
    .filter(Boolean)
    .map((line) => {
      const m = LOG_LINE.exec(line)
      return m
        ? { raw: line, date: m[1], time: m[2], level: m[3], message: m[4] }
        : { raw: line, date: "", time: "", level: "", message: line }
    })
    .reverse()
  return (
    <DataTable
      columns={LOG_COLUMNS}
      data={rows}
      tableId="virt-sync-log"
      flexColumn="message"
      searchable
      searchPlaceholder="Search log…"
    />
  )
}

function SkippedList({ items }: { items: string[] }) {
  if (items.length === 0)
    return (
      <EmptyState title="Nothing was skipped.">
        Everything the last sync found had somewhere to go.
      </EmptyState>
    )
  // The first line is the run's summary when there is one; it reads as a
  // heading rather than another item.
  const [head, ...rest] = items
  const isSummary = /could not be placed|addresses/i.test(head)
  return (
    <div className="space-y-3">
      {isSummary && (
        <p className="max-w-prose rounded-md border border-border bg-muted/30 px-3 py-2 text-sm">
          {head}
        </p>
      )}
      <ul className="divide-y divide-border rounded-md border border-border">
        {(isSummary ? rest : items).map((line, i) => (
          <li key={i} className="px-3 py-1.5 font-mono text-xs">
            {line}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Placement rules, authored from what the source actually contains.
 *
 * The pattern is picked from live discovery rather than typed: a rule that
 * matches nothing looks exactly like no rule at all, so a typo would be
 * invisible. Free text stays available for globs and regexes. */
function PlacementRules({ source }: { source: VirtualizationSource }) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const canEdit = canDo("virtplacementrule", "add")
  const azure = source.kind === "azure"
  const [scope, setScope] = useState(azure ? "datacenter" : "cluster")
  const [pattern, setPattern] = useState("")
  const [siteId, setSiteId] = useState<string | null>(null)
  const [locationId, setLocationId] = useState<string | null>(null)
  const [weight, setWeight] = useState("100")
  // The same form edits an existing rule; null means "adding a new one".
  const [editingId, setEditingId] = useState<string | null>(null)

  const reset = () => {
    setEditingId(null)
    setPattern("")
    setSiteId(null)
    setLocationId(null)
    setWeight("100")
  }
  // useCallback because the columns memo depends on it - a fresh function each
  // render would rebuild the table on every render.
  const startEdit = useCallback((r: VirtPlacementRule) => {
    setEditingId(r.id)
    setScope(r.scope)
    setPattern(r.pattern)
    setSiteId(r.site.id)
    setLocationId(r.location?.id ?? null)
    setWeight(String(r.weight))
  }, [])

  const rules = useQuery({
    queryKey: ["virt-placement-rules", source.id],
    queryFn: () =>
      apiAll<VirtPlacementRule>(
        `/api/virt-placement-rules/?source=${source.id}`
      ),
  })
  const sites = useQuery({
    queryKey: ["sites-picker"],
    queryFn: () => apiAll<{ id: string; name: string }>("/api/sites/?picker=1"),
    staleTime: 5 * 60_000,
  })
  // Only locations inside the chosen site can be used - one outside it would
  // place a device somewhere it physically isn't, and the API refuses it.
  const locations = useQuery({
    queryKey: ["locations-picker", siteId],
    queryFn: () =>
      api<Paginated<{ id: string; name: string }>>(
        `/api/locations/?site=${siteId}&page_size=200`
      ),
    enabled: !!siteId,
    staleTime: 60_000,
  })
  const found = useQuery({
    queryKey: ["virt-discovered", source.id],
    queryFn: () =>
      api<{
        ok: boolean
        datacenter: string[]
        cluster: string[]
        folder: string[]
        host: string[]
      }>(`/api/virtualization-sources/${source.id}/discovered/`),
    staleTime: 60_000,
    retry: false,
  })

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: ["virt-placement-rules", source.id] })
  const save = useMutation({
    mutationFn: () => {
      const body = JSON.stringify({
        source: source.id,
        scope,
        pattern: pattern.trim(),
        site_id: siteId,
        location_id: locationId,
        weight: Number(weight) || 100,
      })
      return editingId
        ? api(`/api/virt-placement-rules/${editingId}/`, {
            method: "PATCH",
            body,
          })
        : api("/api/virt-placement-rules/", { method: "POST", body })
    },
    onSuccess: () => {
      toast.success(editingId ? "Rule updated" : "Rule added")
      reset()
      invalidate()
    },
    onError: (e) => apiErrorToast(e),
  })
  const del = useMutation({
    mutationFn: (r: VirtPlacementRule) =>
      api(`/api/virt-placement-rules/${r.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Rule removed")
      reset()
      invalidate()
    },
    onError: (e) => apiErrorToast(e),
  })

  const rows = rules.data?.results ?? []
  const ruleColumns = useMemo<ColumnDef<VirtPlacementRule>[]>(
    () => [
      {
        id: "scope",
        accessorFn: (r) => r.scope_display,
        header: ({ column }) => <SortHeader column={column} label="Match on" />,
        cell: ({ row }) => (
          <Badge variant="outline" className="text-[10px]">
            {(azure &&
              AZURE_SCOPES.find((s) => s.value === row.original.scope)
                ?.label) ||
              row.original.scope_display}
          </Badge>
        ),
      },
      {
        id: "pattern",
        accessorKey: "pattern",
        header: ({ column }) => <SortHeader column={column} label="Pattern" />,
        cell: ({ row }) => (
          <span className="font-mono text-xs">{row.original.pattern}</span>
        ),
      },
      {
        id: "site",
        accessorFn: (r) => r.site.name,
        header: ({ column }) => <SortHeader column={column} label="Site" />,
        cell: ({ row }) => (
          <Link
            to="/sites/$id"
            params={{ id: row.original.site.id }}
            className="link"
          >
            {row.original.site.name}
          </Link>
        ),
      },
      {
        id: "location",
        accessorFn: (r) => r.location?.name ?? "",
        header: "Location",
        cell: ({ row }) => row.original.location?.name ?? dash,
      },
      {
        id: "weight",
        accessorKey: "weight",
        header: ({ column }) => <SortHeader column={column} label="Weight" />,
        cell: ({ row }) => <span className="num">{row.original.weight}</span>,
      },
      {
        id: "actions",
        enableHiding: false,
        cell: ({ row }) => (
          <RowActions
            removes="DELETE /api/virt-placement-rules/{}/"
            onEdit={canEdit ? () => startEdit(row.original) : undefined}
            onDelete={canEdit ? () => del.mutate(row.original) : undefined}
            deleteLabel="Remove"
          />
        ),
      },
    ],
    [canEdit, del, startEdit, azure]
  )
  // Indexing the whole payload by scope would also reach `ok`, so pick the
  // list explicitly.
  const byScope: Record<string, string[]> = found.data?.ok
    ? {
        datacenter: found.data.datacenter,
        cluster: found.data.cluster,
        folder: found.data.folder,
        host: found.data.host,
      }
    : {}
  const canSave = pattern.trim().length > 0 && !!siteId && !save.isPending

  return (
    <div className="space-y-4">
      <VirtPlaces source={source} />
      {/* The tip is part of the sentence, so it must not wrap onto a line of
          its own - inline-flex keeps the trailing word and the icon together. */}
      <p className="max-w-prose text-sm text-muted-foreground">
        Which site a synced {azure ? "network" : "host"} or VM belongs to,
        decided by where it sits{" "}
        {source.kind === "datalix" ? "at" : azure ? "in" : "in the"}{" "}
        <span className="inline-flex items-center gap-1 whitespace-nowrap">
          {source.kind === "datalix"
            ? "Datalix."
            : azure
              ? "Azure."
              : "hypervisor."}
          <InfoTip>
            {azure ? (
              <>
                A rule for a resource group is used before one for a
                subscription, and that before one for a region. Without a rule,
                a region goes to the site with the same name.
              </>
            ) : (
              <>
                The nearest match wins: host beats folder beats cluster beats
                datacenter, and a folder rule also covers everything nested
                under it. With no rules at all, anything whose datacenter (or
                Proxmox cluster) matches the name of an existing site still
                lands there.
              </>
            )}
          </InfoTip>
        </span>
      </p>

      {rows.length === 0 ? (
        <EmptyState title="No placement rules.">
          {azure
            ? "Without rules, a network or VM goes to the site with the name of its region."
            : "Without rules, a host or VM is placed when its datacenter (or cluster, on Proxmox) matches the name of a site you already have. Add a rule when the names don’t line up."}
        </EmptyState>
      ) : (
        <DataTable
          data={rows}
          total={rules.data?.count}
          columns={ruleColumns}
          tableId="placement-rules"
          flexColumn="pattern"
          embedded
        />
      )}

      {canEdit && (
        <div className="space-y-3 rounded-lg border border-border p-4">
          <p className="text-xs font-medium">
            {editingId ? "Edit rule" : "Add a rule"}
          </p>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[11rem_minmax(14rem,1fr)_13rem_13rem_7rem] lg:items-start">
            <FormSelect
              label="Match on"
              value={scope}
              onChange={(v) => {
                setScope(v ?? (azure ? "datacenter" : "cluster"))
                if (!editingId) setPattern("")
              }}
              options={azure ? AZURE_SCOPES : SCOPES}
            />
            <PatternField
              source={source}
              scope={scope}
              value={pattern}
              onChange={setPattern}
              live={byScope[scope] ?? []}
              placeholder={PATTERN_HINT[scope] ?? "Lab*  ·  regex:^dc-0[12]$"}
              info={
                scope === "ip"
                  ? "A subnet in CIDR form, or a glob. Prefer CIDR - a glob only reaches octet boundaries, so it cannot express a /22. Matches any address the hypervisor reports for the machine. Host addresses come from vSphere over SOAP, so vCenter sources read them on the same call as host hardware."
                  : undefined
              }
            />
            <FormCombobox
              label="Site"
              required
              value={siteId}
              onChange={(v) => {
                setSiteId(v)
                setLocationId(null) // a location only belongs to one site
              }}
              placeholder="Pick a site"
              options={(sites.data?.results ?? []).map((s) => ({
                value: s.id,
                label: s.name,
              }))}
              searchPlaceholder="Search sites…"
              emptyText="No sites."
            />
            <FormCombobox
              label="Location"
              info="Optional. Only locations inside the site above are offered - a location elsewhere would place the machine where it isn't."
              value={locationId}
              onChange={setLocationId}
              noneLabel="None"
              disabled={!siteId}
              options={(locations.data?.results ?? []).map((l) => ({
                value: l.id,
                label: l.name,
              }))}
              searchPlaceholder="Search locations…"
              emptyText="No locations."
            />
            <FormText
              label="Weight"
              info="Only breaks ties between rules that match at the same level - lower wins. Specificity comes first, so a host rule always beats a cluster rule whatever the weights."
              value={weight}
              onChange={setWeight}
            />
          </div>
          <div className="flex items-center gap-2">
            <Button
              writes="POST /api/virt-placement-rules/"
              disabled={!canSave}
              onClick={() => save.mutate()}
            >
              {save.isPending
                ? "Saving…"
                : editingId
                  ? "Save rule"
                  : "Add rule"}
            </Button>
            {editingId && (
              <Button variant="ghost" onClick={reset}>
                Cancel
              </Button>
            )}
          </div>

          {found.isError && (
            <p className="text-xs text-muted-foreground">
              Couldn&rsquo;t read what this source contains - type a pattern by
              hand, or check the connection.
            </p>
          )}
        </div>
      )}
    </div>
  )
}
