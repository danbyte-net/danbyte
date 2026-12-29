import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  api,
  type DnsLiveRecord,
  type DnsRecord,
  type DnsZone,
  type Paginated,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { InfoTip } from "@/components/ui/info-tip"
import { EmptyState } from "@/components/empty-state"
import { QueryError } from "@/components/query-error"
import { DetailShell, DetailHero, DetailTab } from "@/components/detail-shell"
import { SimpleTable, type SimpleColumn } from "@/components/ui/simple-table"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { KvCard, dash, type KvRow } from "@/components/kv-card"
import { TimeCell } from "@/components/cells/time-ago"
import {
  AzureZoneBadge,
  ZoneSource,
} from "@/components/columns/dns-zone-columns"
import { DnsDrifts } from "@/components/integrations/dns-panel"
import { ReconcileTip } from "@/components/integrations/reconcile-tip"
import { DnsRecordsTable } from "@/components/integrations/dns-records-table"
import { Loading } from "@/components/loading"

const OBJECT_TYPE = "integrations.dnszone"
const TABS = ["overview", "records", "live", "journal", "history"] as const
type Tab = (typeof TABS)[number]

export const Route = createFileRoute("/dns-zones/$id")({
  component: ZoneDetail,
})

function ZoneDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["dns-zone", id],
    queryFn: () => api<DnsZone>(`/api/dns-zones/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body zone={q.data} />
}

function Body({ zone }: { zone: DnsZone }) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const [tab, setTab] = useUrlTab<Tab>("overview", "tab", TABS)

  const canImport = canDo("ipaddress", "add")
  const azure = !!zone.source
  const stored = useQuery({
    queryKey: ["dns-records", "zone-count", zone.id],
    queryFn: () =>
      api<Paginated<DnsRecord>>(
        `/api/dns-records/?zone=${zone.id}&page_size=1`
      ),
    enabled: zone.sync,
  })
  // Opening the page doesn't ask the server: only the tab does.
  const live = useQuery({ ...liveQuery(zone.id), enabled: tab === "live" })
  const liveCount =
    live.data?.ok && !live.data.more
      ? live.data.records.length
      : zone.record_count || undefined

  const patchZone = useMutation({
    mutationFn: (body: Partial<Pick<DnsZone, "sync" | "auto_create">>) =>
      api<DnsZone>(`/api/dns-zones/${zone.id}/`, {
        method: "PATCH",
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dns-zone"] })
      qc.invalidateQueries({ queryKey: ["dns-zones"] })
      qc.invalidateQueries({ queryKey: ["dns-records"] })
    },
    onError: (e) => apiErrorToast(e),
  })

  const importAll = useMutation({
    mutationFn: () =>
      api<{ created: number; skipped: number }>(
        "/api/dns-records/import_unmatched/",
        { method: "POST", body: JSON.stringify({ zone: zone.id }) }
      ),
    onSuccess: (r) => {
      toast.success(
        `Imported ${r.created} record${r.created === 1 ? "" : "s"}` +
          (r.skipped
            ? ` - ${r.skipped} skipped (no prefix${azure ? " or VRF" : ""})`
            : "")
      )
      qc.invalidateQueries({ queryKey: ["dns-records"] })
    },
    onError: (e) => apiErrorToast(e),
  })

  const attributes: KvRow[] = [
    { label: "Zone", value: <span className="font-mono">{zone.name}</span> },
    {
      label: azure ? "Source" : "Server",
      value: azure || zone.connection ? <ZoneSource zone={zone} /> : dash,
    },
    {
      label: "Type",
      value: zone.managed
        ? "Managed (authored in Danbyte)"
        : zone.zone_type || dash,
    },
    {
      label: "Direction",
      value: zone.is_reverse ? "Reverse (PTR)" : "Forward",
    },
    ...(zone.resource_group
      ? [{ label: "Resource group", value: zone.resource_group }]
      : []),
    ...(zone.networks.length > 0
      ? [
          {
            label: "Virtual networks",
            value: (
              <span className="flex flex-col gap-1">
                {zone.networks.map((n, i) => (
                  <span key={i} className="flex items-center gap-2">
                    {n.name}
                    {n.registration && (
                      <Badge variant="outline" className="text-[10px]">
                        Registers VMs
                      </Badge>
                    )}
                    <span className="text-xs text-muted-foreground">
                      {n.vrfs.length
                        ? `VRF ${n.vrfs.join(", ")}`
                        : n.known
                          ? "No prefix yet"
                          : "Not in Danbyte"}
                    </span>
                  </span>
                ))}
              </span>
            ),
          },
        ]
      : []),
    {
      label: azure ? "Record sets in Azure" : "Records on server",
      value: <span className="num">{zone.record_count}</span>,
    },
    {
      label: "Last seen by sync",
      value: zone.last_seen_at ? <TimeCell iso={zone.last_seen_at} /> : dash,
    },
    ...(zone.missing_since
      ? [
          {
            label: "Gone from Azure since",
            value: <TimeCell iso={zone.missing_since} />,
          },
        ]
      : []),
  ]

  return (
    <DetailShell
      backTo="/dns-zones"
      backLabel="DNS zones"
      title={zone.name}
      presence={{ type: "dnszone", id: zone.id }}
      hero={
        <DetailHero
          title={zone.name}
          mono
          badges={
            <>
              <Badge variant="outline" className="text-[10px]">
                {zone.zone_type || "zone"}
                {zone.is_reverse ? " · reverse" : ""}
              </Badge>
              {azure && (
                <Badge variant="outline" className="text-[10px]">
                  Azure
                </Badge>
              )}
              <AzureZoneBadge zone={zone} />
              {zone.managed && (
                <Badge
                  variant="outline"
                  className="text-[10px] text-muted-foreground"
                >
                  managed
                </Badge>
              )}
              {zone.sync ? (
                <Badge variant="success" className="text-[10px]">
                  reconciled
                </Badge>
              ) : (
                <Badge variant="secondary" className="text-[10px]">
                  not reconciled
                </Badge>
              )}
            </>
          }
          subtitle={
            <span className="text-[12px] text-muted-foreground">
              {zone.source_name || zone.connection_name}
            </span>
          }
        />
      }
      actions={
        canDo("dnszone", "change") && (
          <div className="flex items-center gap-4">
            <span className="flex items-center gap-2 text-xs text-muted-foreground">
              Reconcile
              <ReconcileTip />
              <Switch
                checked={zone.sync}
                disabled={patchZone.isPending}
                onCheckedChange={(on) => patchZone.mutate({ sync: on })}
                aria-label="Reconcile zone"
              />
            </span>
            {zone.sync && (
              <span className="flex items-center gap-2 text-xs text-muted-foreground">
                Auto-add to IPAM
                <InfoTip>
                  Adds an IP address for each record that has none, at every
                  sync. A prefix that contains it must exist.
                </InfoTip>
                <Switch
                  checked={zone.auto_create}
                  disabled={patchZone.isPending}
                  onCheckedChange={(on) =>
                    patchZone.mutate({ auto_create: on })
                  }
                  aria-label="Auto-create IPs from records"
                />
              </span>
            )}
          </div>
        )
      }
      tabs={[
        { value: "overview", label: "Overview" },
        {
          value: "records",
          label: "Records",
          count: zone.sync ? stored.data?.count : undefined,
        },
        ...(zone.connection || zone.state === "read"
          ? [{ value: "live", label: "Live records", count: liveCount }]
          : []),
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(t) => setTab(t as Tab)}
    >
      <DetailTab value="overview">
        <div className="max-w-2xl">
          <KvCard title="Attributes" rows={attributes} />
        </div>
      </DetailTab>

      <DetailTab value="records">
        {!zone.sync ? (
          <EmptyState title="This zone isn't reconciled.">
            Turn on Reconcile to compare its A, AAAA and PTR records with your
            IP addresses. The Live records tab always shows{" "}
            {azure ? "what Azure has now" : "the server's current contents"}.
          </EmptyState>
        ) : (
          <div className="space-y-2">
            {azure && <DnsDrifts of={{ zone: zone.id }} azure />}
            <div className="flex items-center justify-between gap-3">
              <h3 className="flex items-center gap-1.5 text-sm font-medium">
                Records
                <InfoTip>
                  Address records (A/AAAA/PTR) synced from this zone, linked to
                  their IP addresses. Other types (CNAME, MX, TXT…) aren't
                  stored - see the Live records tab for the full dump.
                </InfoTip>
              </h3>
              {canImport && (
                <Button
                  writes="POST /api/dns-records/import_unmatched/"
                  size="sm"
                  variant="outline"
                  disabled={importAll.isPending}
                  onClick={() => importAll.mutate()}
                >
                  {importAll.isPending
                    ? "Importing…"
                    : "Add all unmatched to IPAM"}
                </Button>
              )}
            </div>
            <DnsRecordsTable
              params={`zone=${zone.id}`}
              queryKey={["dns-records", "zone", zone.id]}
              showZone={false}
              empty="No address records synced yet."
              searchable
            />
          </div>
        )}
      </DetailTab>

      <DetailTab value="live">
        {(zone.connection || zone.state === "read") && (
          <LiveRecords zone={zone} />
        )}
      </DetailTab>

      <DetailTab value="journal">
        <JournalPanel objectType={OBJECT_TYPE} objectId={zone.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType={OBJECT_TYPE} objectId={zone.id} />
      </DetailTab>
    </DetailShell>
  )
}

const liveColumns: SimpleColumn<DnsLiveRecord>[] = [
  {
    id: "name",
    header: "Name",
    cell: (r) => <span className="font-mono text-xs">{r.HostName}</span>,
  },
  { id: "type", header: "Type", cell: (r) => r.rtype },
  {
    id: "ttl",
    header: "TTL",
    cell: (r) => <span className="text-muted-foreground">{r.ttl}</span>,
  },
  {
    id: "data",
    header: "Data",
    flex: true,
    cell: (r) => <span className="font-mono text-xs">{r.data || dash}</span>,
  },
]

const liveQuery = (zoneId: string) => ({
  queryKey: ["dns-zone-records", zoneId],
  queryFn: () =>
    api<{
      ok: boolean
      records: DnsLiveRecord[]
      more?: boolean
      error?: string
    }>(`/api/dns-zones/${zoneId}/records/`),
  staleTime: 30_000,
})

function LiveRecords({ zone }: { zone: DnsZone }) {
  const q = useQuery(liveQuery(zone.id))
  const rows = q.data?.records ?? []
  return (
    <div>
      {q.isLoading && (
        <p className="text-sm text-muted-foreground">
          {zone.source ? "Asking Azure…" : "Asking the server directly…"}
        </p>
      )}
      {q.isError && <QueryError error={q.error} />}
      {q.data && !q.data.ok && (
        <p className="text-sm text-destructive">{q.data.error}</p>
      )}
      {q.data?.more && (
        <p className="mb-2 text-sm text-muted-foreground">
          The first 500 record sets. The rest is in the Azure portal.
        </p>
      )}
      {rows.length > 0 && (
        <div className="max-h-[70vh] overflow-auto">
          <SimpleTable
            columns={liveColumns}
            data={rows}
            getRowKey={(_, i) => i}
          />
        </div>
      )}
      {q.data?.ok && rows.length === 0 && (
        <p className="text-sm text-muted-foreground">The zone is empty.</p>
      )}
    </div>
  )
}
