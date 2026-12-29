import { useState } from "react"
import { useHiddenCustomFieldKeys } from "@/components/custom-field-display"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useUrlTab } from "@/lib/use-url-tab"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Copy, Play, Router, Table as TableIcon } from "lucide-react"
import { toast } from "sonner"

import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { useObjectReportItem } from "@/components/object-report"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { AddHostMenu } from "@/components/discovery/add-host"
import {
  FindingsNotice,
  HostFindings,
  useHostFindings,
} from "@/components/discovery/host-findings"
import { useDiscoveryStatus } from "@/components/discovery/status"
import { ServicesPane } from "@/components/services-pane"
import { JournalPanel } from "@/components/audit/journal-panel"
import { ObjectDocuments } from "@/components/object-documents"
import { ObjectViolationBadge } from "@/components/compliance/violation-badge"

import { api, type IPAddress, type IPRange } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { parseCidr, bigIntToIp, ipToBigInt } from "@/lib/prefix-tree"
import { DhcpBadge } from "@/components/dhcp-badge"
import { VlanBadge } from "@/components/cells/vlan-badge"
import { copyWithToast } from "@/lib/clipboard"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { KvCard, type KvRow } from "@/components/kv-card"
import { ColorBadge } from "@/components/cells/color-badge"
import { TagList } from "@/components/cells/tag-list"
import { TimeCell } from "@/components/cells/time-ago"
import { CatalogCell } from "@/components/cells/catalog-cell"
import { DeviceCell } from "@/components/cells/device-cell"
import { VrfCell } from "@/components/cells/vrf-cell"
import { RoleChip } from "@/components/role-chip"
import { IpDeleteDialog } from "@/components/ip-delete-dialog"
import { IpMonitoring } from "@/components/monitoring/ip-monitoring"
import { CertificatesPanel } from "@/components/monitoring/certificates-panel"
import { SSHHostKeysPanel } from "@/components/monitoring/ssh-host-keys-panel"
import { IpMonitoringSummary } from "@/components/monitoring/ip-monitoring-summary"
import { WithFound } from "@/components/discovery/found-value"
import { ThroughNat, ipNatRows, useIpNat } from "@/components/ip-nat"
import { DnsNameLink } from "@/components/cells/dns-name-link"
import { QueryError } from "@/components/query-error"
import { Loading } from "@/components/loading"
import {
  DnsRecordsTable,
  useDnsEnabled,
} from "@/components/integrations/dns-records-table"
import {
  EditButton,
  DeleteButton,
  CloneMenuItem,
} from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { useMe, objCan } from "@/lib/use-me"
import { apiErrorToast } from "@/lib/api-toast"
import { ObjectSlaPanel } from "@/components/monitoring/sla-add"
import {
  ApplicationFlowPane,
  useFlowCount,
} from "@/components/application-flow-pane"
import {
  PrtgSensorsSection,
  usePrtgSensors,
} from "@/components/prtg/sensors-tab"
import { ObjectPinnedSensors } from "@/components/prtg/sensor-pins"

export const Route = createFileRoute("/ips/$id")({ component: IPDetail })

function IPDetail() {
  const { id } = Route.useParams()
  const query = useQuery({
    queryKey: ["ip", id],
    queryFn: () => api<IPAddress>(`/api/ips/${id}/`),
  })

  if (query.isLoading) return <Loading />
  if (query.isError)
    return (
      <div className="p-6">
        <QueryError error={query.error} />
      </div>
    )
  if (!query.data) return null
  return <IPDetailBody ip={query.data} />
}

function IPDetailBody({ ip }: { ip: IPAddress }) {
  const [deleteOpen, setDeleteOpen] = useState<IPAddress | null>(null)
  const report = useObjectReportItem("ipaddress", ip.id, ip.ip_address)
  const [tab, setTab] = useUrlTab<
    | "overview"
    | "monitoring"
    | "sensors"
    | "certificates"
    | "services"
    | "flows"
    | "documents"
    | "journal"
    | "history"
  >("overview")
  // PRTG sensors that reach their device on this address; the tab shows once
  // there is one (none while the integration is off).
  const prtgSensors = usePrtgSensors({ ip_address: ip.id })
  const sensorCount = prtgSensors.data?.length ?? 0
  // The sensor whose panel is open on the Sensors tab; a pinned tile on the
  // Overview opens it there.
  const discovery = useDiscoveryStatus()
  const found = useHostFindings({ kind: "ip_address", id: ip.id })
  const [sensor, setSensor] = useState<string | null>(null)
  const qc = useQueryClient()
  const { canDo, humanIds } = useMe()

  // Header "Check now" - runs every check on this IP and refreshes the
  // monitoring summary + tab. Reuses the same endpoint as the Monitoring tab.
  const checkNow = useMutation({
    mutationFn: () =>
      api<{ count: number; results: { status: string }[] }>(
        `/api/monitoring/ips/${ip.id}/check-now/`,
        { method: "POST" }
      ),
    onSuccess: (data) => {
      const up = data.results.filter((r) => r.status === "up").length
      toast.success(
        data.count === 0
          ? "No checks on this IP yet"
          : `Ran ${data.count} check${data.count === 1 ? "" : "s"} - ${up} up`
      )
      qc.invalidateQueries({ queryKey: ["ip-checks", ip.id] })
    },
    onError: (err) => apiErrorToast(err),
  })

  const setGateway = useMutation({
    mutationFn: () => api(`/api/ips/${ip.id}/set-gateway/`, { method: "POST" }),
    onSuccess: () => {
      toast.success(`${ip.ip_address} is the gateway of ${ip.prefix?.cidr}`)
      for (const key of ["ip", "ips", "prefix", "prefixes", "prefix-ips"])
        qc.invalidateQueries({ queryKey: [key] })
    },
    onError: (err) => apiErrorToast(err),
  })
  const canBeGateway =
    !!ip.prefix &&
    ip.prefix.gateway !== ip.ip_address &&
    canDo("prefix", "change") &&
    objCan(ip, "change", canDo("ipaddress", "change"))

  const family: 4 | 6 = ip.ip_address.includes(":") ? 6 : 4
  const flows = useFlowCount({ kind: "ip", id: ip.id })
  const dnsEnabled = useDnsEnabled()
  const nat = useIpNat(ip)
  // An address of its own machine never shows somebody else's.
  const behind = ip.assigned_device || ip.assigned_vm ? undefined : nat.owner

  // The IP range this address falls inside, if any - containment is computed
  // client-side over the prefix's few ranges, same as the prefix IPs pane.
  const rangesQuery = useQuery({
    queryKey: ["prefix-ip-ranges", ip.prefix?.id],
    queryFn: () => apiAll<IPRange>(`/api/ip-ranges/?prefix=${ip.prefix!.id}`),
    enabled: !!ip.prefix,
    staleTime: 60_000,
  })
  const containingRange = (() => {
    const n = ipToBigInt(ip.ip_address)
    if (n == null) return null
    for (const r of rangesQuery.data?.results ?? []) {
      const lo = ipToBigInt(r.start_address)
      const hi = ipToBigInt(r.end_address)
      if (lo != null && hi != null && n >= lo && n <= hi) return r
    }
    return null
  })()

  // ─── Row collections - single source of truth for table render + copy ─

  const detailsRows: KvRow[] = [
    ...(humanIds && ip.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{ip.numid}</span>,
            copy: `#${ip.numid}`,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Description",
      value: ip.description || <span className="text-muted-foreground">-</span>,
      copy: ip.description,
    },
    {
      label: "Reservation note",
      value: ip.reservation_note || (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.reservation_note,
    },
    {
      label: "Status",
      value: <CatalogCell value={ip.status} />,
      copy: ip.status?.name ?? "",
    },
    {
      label: "Role",
      value: <RoleChip role={ip.role} />,
      copy: ip.role?.name ?? "",
    },
    {
      label: "Device",
      value: ip.assigned_device ? (
        <span className="inline-flex items-center gap-2">
          <DeviceCell device={ip.assigned_device} />
          {ip.is_primary_for_device && (
            <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
              primary
            </Badge>
          )}
          {ip.is_secondary_for_device && (
            <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
              secondary
            </Badge>
          )}
          {ip.is_oob_for_device && (
            <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
              OOB
            </Badge>
          )}
        </span>
      ) : behind?.assigned_device ? (
        <span className="inline-flex items-center gap-2">
          <DeviceCell device={behind.assigned_device} />
          <ThroughNat rule={nat.to[0]} />
        </span>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: (ip.assigned_device ?? behind?.assigned_device)?.name ?? "",
    },
    {
      label: "Interface",
      value: ip.assigned_interface ? (
        <Link
          to="/interfaces/$id"
          params={{ id: ip.assigned_interface.id }}
          className="link font-mono"
        >
          {ip.assigned_interface.name}
        </Link>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.assigned_interface?.name ?? "",
    },
    {
      label: "Virtual machine",
      value: ip.assigned_vm ? (
        <Link
          to="/virtual-machines/$id"
          params={{ id: ip.assigned_vm.id }}
          className="link"
        >
          {ip.assigned_vm.name}
        </Link>
      ) : behind?.assigned_vm ? (
        <span className="inline-flex items-center gap-2">
          <Link
            to="/virtual-machines/$id"
            params={{ id: behind.assigned_vm.id }}
            className="link"
          >
            {behind.assigned_vm.name}
          </Link>
          <ThroughNat rule={nat.to[0]} />
        </span>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: (ip.assigned_vm ?? behind?.assigned_vm)?.name ?? "",
    },
    {
      label: "VM interface",
      value: ip.assigned_vm_interface ? (
        <span className="font-mono">{ip.assigned_vm_interface.name}</span>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.assigned_vm_interface?.name ?? "",
    },
    ...ipNatRows(nat.to, nat.from),
    {
      label: "Switch",
      value: ip.switch ? (
        <DeviceCell device={ip.switch} />
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.switch?.name ?? "",
    },
    {
      label: "Switch port",
      value: ip.switch_interface ? (
        <span className="inline-flex items-center gap-2">
          <Link
            to="/interfaces/$id"
            params={{ id: ip.switch_interface.id }}
            className="link font-mono"
          >
            {ip.switch_interface.name}
          </Link>
          {ip.switch_interface.virtual_chassis && (
            <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
              {ip.switch_interface.virtual_chassis.name}
            </Badge>
          )}
        </span>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.switch_interface?.name ?? "",
    },
    {
      label: "MAC address",
      value: ip.mac_address ? (
        <Link
          to="/macs/$mac"
          params={{ mac: ip.mac_address }}
          className="link font-mono"
        >
          {ip.mac_address}
        </Link>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.mac_address,
    },
    {
      label: "CIDR",
      value: ip.cidr ? (
        <span className="font-mono">{ip.cidr}</span>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.cidr ?? "",
    },
    {
      label: "DNS name",
      value: (
        <WithFound findings={found.overview} place="dns_name" empty>
          <DnsNameLink name={ip.dns_name} />
        </WithFound>
      ),
      copy: ip.dns_name,
    },
    {
      label: "Last seen",
      value: ip.last_seen ? (
        <TimeCell iso={ip.last_seen} />
      ) : (
        <span className="text-muted-foreground">never</span>
      ),
      copy: ip.last_seen ?? "",
    },
    {
      label: "Discovered",
      value: ip.discovered ? (
        <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
          discovered
        </Badge>
      ) : (
        <span className="text-muted-foreground">no</span>
      ),
      copy: ip.discovered ? "discovered" : "no",
    },
  ]

  const hiddenCf = useHiddenCustomFieldKeys("ipaddress")
  const cfEntries = Object.entries(ip.custom_fields ?? {}).filter(
    ([k]) => k && !k.startsWith("_") && !hiddenCf.has(k)
  )
  const customFieldRows: KvRow[] = cfEntries.map(([k, v]) => ({
    label: k,
    value: renderCustomValue(v),
    copy: typeof v === "string" ? v : JSON.stringify(v),
  }))

  const networkRows: KvRow[] = [
    {
      label: "Prefix",
      value: ip.prefix ? (
        <Link
          to="/prefixes/$id"
          params={{ id: ip.prefix.id }}
          className="link font-mono"
        >
          {ip.prefix.cidr}
        </Link>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.prefix?.cidr ?? "",
    },
    // Only when the address actually falls inside a range - a "-" row for
    // every IP would just be noise.
    ...(containingRange
      ? [
          {
            label: "Range",
            value: (
              <span className="inline-flex items-center gap-1.5">
                <Link
                  to="/ip-ranges/$id"
                  params={{ id: containingRange.id }}
                  className="link font-mono"
                >
                  {containingRange.start_address} –{" "}
                  {containingRange.end_address}
                </Link>
                {containingRange.role && (
                  <RoleChip role={containingRange.role} />
                )}
                {containingRange.dhcp === "exclusion" && (
                  <DhcpBadge state="exclusion" />
                )}
              </span>
            ),
            copy: `${containingRange.start_address}-${containingRange.end_address}`,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "VRF",
      value: <VrfCell vrf={ip.prefix?.vrf ?? null} />,
      copy: ip.prefix?.vrf?.name ?? "Global",
    },
    {
      label: "Site",
      value: ip.prefix?.site?.name ?? (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.prefix?.site?.name ?? "",
    },
    {
      label: "VLAN",
      value: ip.prefix?.vlan ? (
        <VlanBadge vlan={ip.prefix.vlan} />
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.prefix?.vlan
        ? `${ip.prefix.vlan.vlan_id} ${ip.prefix.vlan.name}`
        : "",
    },
    {
      label: "Gateway",
      value: ip.prefix?.gateway ? (
        <span className="font-mono">{ip.prefix.gateway}</span>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
      copy: ip.prefix?.gateway ?? "",
    },
    {
      label: "Family",
      value: <span className="font-mono">IPv{family}</span>,
      copy: `IPv${family}`,
    },
  ]

  // Minimal subnet info - full breakdown lives on the prefix page.
  const subnetRows: KvRow[] = ip.prefix ? subnetBasics(ip.prefix.cidr) : []

  // ─── Copy actions ─────────────────────────────────────────────────────

  async function copyIp() {
    await copyWithToast(ip.ip_address, `Copied ${ip.ip_address}`)
  }

  async function copyAllAsTable() {
    const fmt = (rows: KvRow[]) =>
      rows.map((r) => `${r.label}\t${r.copy ?? ""}`).join("\n")
    const blocks = [
      `IP\t${ip.ip_address}`,
      "",
      fmt(detailsRows),
      "",
      "# Network",
      fmt(networkRows),
    ]
    if (customFieldRows.length > 0) {
      blocks.push("", "# Custom fields", fmt(customFieldRows))
    }
    if (subnetRows.length > 0) {
      blocks.push("", "# Subnet", fmt(subnetRows))
    }
    await copyWithToast(blocks.join("\n"), "Copied IP details to clipboard")
  }

  return (
    <DetailShell
      backTo="/prefixes"
      backLabel="Prefixes"
      crumbs={
        ip.prefix && (
          <Link
            to="/prefixes/$id"
            params={{ id: ip.prefix.id }}
            className="font-mono hover:text-foreground"
          >
            {ip.prefix.cidr}
          </Link>
        )
      }
      title={<span className="font-mono">{ip.ip_address}</span>}
      presence={{ type: "ipaddress", id: ip.id }}
      edit={
        objCan(ip, "change", canDo("ipaddress", "change")) && (
          <EditButton to="/ips/$id/edit" params={{ id: ip.id }} />
        )
      }
      actions={
        <>
          <Button
            writes="POST /api/monitoring/ips/{}/check-now/"
            variant="outline"
            size="sm"
            onClick={() => checkNow.mutate()}
            // An excluded address is not checked (the server answers 409).
            disabled={checkNow.isPending || !!ip.monitoring_excluded}
          >
            <Play className="h-3.5 w-3.5" />
            {checkNow.isPending ? "Checking…" : "Check now"}
          </Button>
          {discovery.data?.active && !ip.assigned_device && !ip.assigned_vm && (
            <AddHostMenu ipId={ip.id} />
          )}
          <Button variant="outline" size="sm" onClick={copyIp}>
            <Copy className="h-3.5 w-3.5" /> Copy IP
          </Button>
        </>
      }
      exports={
        <>
          <DropdownMenuItem onSelect={copyAllAsTable}>
            <TableIcon className="h-3.5 w-3.5" /> Copy as table
          </DropdownMenuItem>
          {report.item}
        </>
      }
      more={
        (canBeGateway || canDo("ipaddress", "add")) && (
          <>
            {canBeGateway && (
              <DropdownMenuItem
                writes="POST /api/ips/{}/set-gateway/"
                disabled={setGateway.isPending}
                onSelect={() => setGateway.mutate()}
              >
                <Router className="h-3.5 w-3.5" /> Set as gateway
              </DropdownMenuItem>
            )}
            {canDo("ipaddress", "add") && (
              <CloneMenuItem to="/ips/new" search={{ clone: ip.id }} />
            )}
          </>
        )
      }
      remove={
        objCan(ip, "delete", canDo("ipaddress", "delete")) && (
          <DeleteButton onClick={() => setDeleteOpen(ip)} />
        )
      }
      hero={
        <DetailHero
          title={ip.ip_address}
          mono
          badges={
            <>
              <ObjectViolationBadge type="ipaddress" id={ip.id} />
              {ip.status && <CatalogCell value={ip.status} />}
              {ip.role && (
                <RoleChip
                  role={ip.role}
                  showVirtualTag
                  isVirtual={ip.role.is_virtual}
                />
              )}
              {ip.dhcp && <DhcpBadge state={ip.dhcp} />}
              {/* The containing subnet's zone (via its VLAN) - where this IP
                  lives, firewall-wise. */}
              {ip.prefix?.vlan?.zone && (
                <ColorBadge
                  name={ip.prefix.vlan.zone.name}
                  color={ip.prefix.vlan.zone.color || undefined}
                />
              )}
            </>
          }
          tags={ip.tags.length > 0 && <TagList tags={ip.tags} listTo="/ips" />}
          description={ip.description}
        >
          {ip.reservation_note && (
            <p className="max-w-prose text-xs text-muted-foreground italic">
              <span className="mr-1 text-muted-foreground/80">
                Reservation note -
              </span>
              {ip.reservation_note}
            </p>
          )}
        </DetailHero>
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "monitoring", label: "Monitoring" },
        ...(sensorCount > 0
          ? [{ value: "sensors", label: "Sensors", count: sensorCount }]
          : []),
        {
          value: "certificates",
          label: "Certificates",
          count: ip.certificate_count,
        },
        ...(canDo("service", "view") || found.rows.length > 0
          ? [
              {
                value: "services",
                label: "Services",
                count: ip.service_count || undefined,
                found: found.rows.length,
              },
            ]
          : []),
        ...(canDo("applicationflow", "view")
          ? [{ value: "flows", label: "Flows", count: flows }]
          : []),
        { value: "documents", label: "Documents", count: ip.document_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <div className="mb-6 empty:hidden">
          <FindingsNotice host={{ kind: "ip_address", id: ip.id }} />
        </div>
        <div className="mb-6">
          <IpMonitoringSummary
            ipId={ip.id}
            lastSeen={ip.last_seen}
            onOpenMonitoring={() => setTab("monitoring")}
          />
        </div>

        <div className="mb-6 empty:hidden">
          <ObjectPinnedSensors
            parent={{ ip_address: ip.id }}
            onOpen={(id) => {
              setSensor(id)
              setTab("sensors")
            }}
          />
        </div>

        <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-2">
          <KvCard title="Details" rows={detailsRows} />
          <KvCard title="Network" rows={networkRows} />
        </div>

        {customFieldRows.length > 0 && (
          <div className="mt-6">
            <KvCard title="Custom fields" rows={customFieldRows} />
          </div>
        )}

        {subnetRows.length > 0 && (
          <div className="mt-6">
            <KvCard title="Subnet" rows={subnetRows} />
          </div>
        )}

        {dnsEnabled && (
          <div className="mt-6">
            <h3 className="mb-2 text-sm font-medium">DNS records</h3>
            <DnsRecordsTable
              params={`ip_address=${ip.id}`}
              queryKey={["dns-records", "ip", ip.id]}
              empty="No DNS records for this address."
              tableId="ip-dns-records"
            />
          </div>
        )}

        <div className="mt-6 flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
          <span className="flex items-center gap-1">
            <span className="text-muted-foreground/70">Created</span>
            <TimeCell iso={ip.created_at} />
          </span>
          <span className="flex items-center gap-1">
            <span className="text-muted-foreground/70">Updated</span>
            <TimeCell iso={ip.updated_at} />
          </span>
        </div>
      </DetailTab>

      <DetailTab value="monitoring">
        <IpMonitoring
          ip={{
            id: ip.id,
            ip_address: ip.ip_address,
            flap_exclude: ip.flap_exclude,
          }}
          canChange={objCan(ip, "change", canDo("ipaddress", "change"))}
        />
        <div className="mt-6">
          <ObjectSlaPanel objectType="api.ipaddress" objectId={ip.id} />
        </div>
      </DetailTab>

      <DetailTab value="sensors">
        <PrtgSensorsSection
          scope={{ ip_address: ip.id }}
          selected={sensor ?? undefined}
          onSelect={setSensor}
        />
      </DetailTab>

      <DetailTab value="certificates">
        <div className="space-y-6">
          <CertificatesPanel objectType="api.ipaddress" objectId={ip.id} />
          {!ip.assigned_device && !ip.assigned_vm && (
            <SSHHostKeysPanel deviceId={ip.id} hostField="ip_address" />
          )}
        </div>
      </DetailTab>

      <DetailTab value="services">
        <div className="space-y-6">
          {canDo("service", "view") && (
            <ServicesPane
              parent={{
                kind: "ip",
                id: ip.id,
                device: ip.assigned_device?.id,
                vm: ip.assigned_vm?.id,
              }}
            />
          )}
          <HostFindings findings={found.rows} />
        </div>
      </DetailTab>

      <DetailTab value="flows">
        <ApplicationFlowPane scope={{ kind: "ip", id: ip.id }} />
      </DetailTab>

      <DetailTab value="documents">
        <ObjectDocuments objectType="api.ipaddress" objectId={ip.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.ipaddress" objectId={ip.id} />
      </DetailTab>

      <DetailTab value="history">
        <ChangeLogPanel objectType="api.ipaddress" objectId={ip.id} />
      </DetailTab>

      <IpDeleteDialog
        ip={deleteOpen}
        onOpenChange={(o) => !o && setDeleteOpen(null)}
        onDeleted={() => window.history.back()}
      />
      {report.dialog}
    </DetailShell>
  )
}

// ─── Reusable kv-table ─────────────────────────────────────────────────

function renderCustomValue(v: unknown): React.ReactNode {
  if (v === null || v === undefined || v === "") {
    return <span className="text-muted-foreground">-</span>
  }
  if (typeof v === "boolean") {
    return v ? (
      <Badge variant="secondary">true</Badge>
    ) : (
      <Badge variant="outline">false</Badge>
    )
  }
  if (typeof v === "number") return <span className="num">{v}</span>
  if (typeof v === "string") return v
  // arrays / objects: render as a compact JSON string. Power-users can
  // copy the cell via the row's copy button to get the full JSON.
  return (
    <span className="font-mono text-xs text-muted-foreground">
      {JSON.stringify(v)}
    </span>
  )
}

// ─── Subnet helpers ────────────────────────────────────────────────────

// Tiny subnet decoder (IPv4 or IPv6) for the Network table's "Subnet"
// sub-block. Renders network, range and (v4 only) netmask + broadcast -
// using BigInt math so v6 doesn't overflow. The full breakdown lives on the
// prefix detail page.
function subnetBasics(cidr: string): KvRow[] {
  const c = parseCidr(cidr)
  if (!c) return []
  const ip = (n: bigint) => bigIntToIp(n, c.family)
  const network = c.start
  const broadcast = c.end
  // Usable range: v4 /≤30 trims network+broadcast; v6 /≤126 trims only the
  // network (no broadcast); point-to-point / host prefixes keep everything.
  let first = network
  let last = broadcast
  if (c.family === 4 && c.prefixlen <= 30) {
    first = network + 1n
    last = broadcast - 1n
  } else if (c.family === 6 && c.prefixlen <= 126) {
    first = network + 1n
  }
  const rows: KvRow[] = [
    {
      label: "Network",
      value: <span className="font-mono">{ip(network)}</span>,
      copy: ip(network),
    },
  ]
  if (c.family === 4) {
    const mask =
      c.prefixlen === 0
        ? 0n
        : (((1n << BigInt(c.prefixlen)) - 1n) << BigInt(32 - c.prefixlen)) &
          0xffffffffn
    rows.push({
      label: "Netmask",
      value: <span className="font-mono">{ip(mask)}</span>,
      copy: ip(mask),
    })
  }
  rows.push({
    label: "Usable range",
    value: (
      <span className="font-mono">
        {ip(first)} – {ip(last)}
      </span>
    ),
    copy: `${ip(first)} – ${ip(last)}`,
  })
  if (c.family === 4 && c.prefixlen <= 30) {
    rows.push({
      label: "Broadcast",
      value: <span className="font-mono">{ip(broadcast)}</span>,
      copy: ip(broadcast),
    })
  }
  return rows
}
