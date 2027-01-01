import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { WithFound } from "@/components/discovery/found-value"
import { PlatformCell } from "@/components/cells/platform-cell"
import { LifecycleBar, hasLifetime } from "@/components/cells/lifecycle-cell"
import {
  SoftwareVersionSourceText,
  SoftwareTargetText,
  SoftwareVersionText,
} from "@/components/cells/software-version-cell"
import { CatalogCell } from "@/components/cells/catalog-cell"
import { SpecSheetMenuItems } from "@/components/spec-sheet-button"
import { useUrlTab } from "@/lib/use-url-tab"
import { listRowFromCache } from "@/lib/list-row-cache"
import { Loading } from "@/components/loading"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import {
  GitCompareArrows,
  RefreshCw,
  Target,
  TriangleAlert,
} from "lucide-react"
import { useCallback, useState } from "react"

import { api, type VirtualMachine } from "@/lib/api"
import { TagList } from "@/components/cells/tag-list"
import { CustomFieldValues } from "@/components/custom-field-display"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { RECORDS } from "@/lib/tab-groups"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { DnsNameLink } from "@/components/cells/dns-name-link"
import { QueryError } from "@/components/query-error"
import { VmDeleteDialog } from "@/components/vm-delete-dialog"
import { Badge } from "@/components/ui/badge"
import { DriftDot } from "@/components/monitoring/device-drift-badge"
import { StatusBadge } from "@/components/status-badge"
import { ObjectViolationBadge } from "@/components/compliance/violation-badge"
import { PowerBadge } from "@/components/cells/power-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { useMe } from "@/lib/use-me"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { ObjectDocuments } from "@/components/object-documents"
import { VMInterfacesPane } from "@/components/vm-interfaces-pane"
import { AssignedIpsPane } from "@/components/assigned-ips-pane"
import { VmSnmpCard } from "@/components/vm-snmp-card"
import { VmTopologyCard } from "@/components/vm-topology-card"
import { CertificatesPanel } from "@/components/monitoring/certificates-panel"
import { lineSearch } from "@/components/compliance/use-config-marks"
import { ConfigContextPanel } from "@/components/config-context-panel"
import { VmConfigBackups } from "@/components/oxidized/device-config-backups"
import {
  FindingsNotice,
  HostFindings,
  useHostFindings,
} from "@/components/discovery/host-findings"
import { ServicesPane } from "@/components/services-pane"
import { InstalledSoftwarePane } from "@/components/installed-software-pane"
import {
  ApplicationFlowPane,
  useFlowCount,
} from "@/components/application-flow-pane"
import { IpMonitoring } from "@/components/monitoring/ip-monitoring"
import { MonitoredAddressSection } from "@/components/monitoring/monitored-addresses"
import {
  MonitoringBar,
  MonitoringHeaderBadge,
} from "@/components/monitoring/monitoring-bar"
import { KvCard, type KvRow, mono, dash } from "@/components/kv-card"
import {
  VmBuildCard,
  VmDisks,
  VmDriftCard,
  useVmDrift,
  VmProvisionButton,
  hasBuild,
} from "@/components/vm-build"
import { DeviceProfilesCard } from "@/components/device-profiles-card"
import {
  SoftwareSummaryCard,
  useSoftwareSummary,
} from "@/components/software-summary-card"
import { ObjectSlaPanel } from "@/components/monitoring/sla-add"
import { PrtgMonitoringRow } from "@/components/prtg/monitoring-row"
import {
  PrtgSensorsTab,
  linkedSensorCount,
  usePrtgLinks,
} from "@/components/prtg/sensors-tab"
import { usePrtgEnabled } from "@/components/prtg/group-picker"
import { RoutingPanel } from "@/components/routing/device-routing-panel"
import { PinnedSensorsCard } from "@/components/prtg/sensor-pins"
import {
  VulnerabilitiesTab,
  vulnTabSearch,
} from "@/components/vulnerabilities/vulnerabilities-tab"
import { useVulnSettings } from "@/components/vulnerabilities/use-vuln-settings"
import { HostVulnBadge } from "@/components/vulnerabilities/badges"
import {
  PackagesTab,
  usePackagesTab,
} from "@/components/discovery/packages-tab"
import { OsUpdated, UpdatesTab } from "@/components/discovery/updates-tab"
import { DeviceCredentialsCard } from "@/components/device-credentials-card"
import {
  ProviderFactsCard,
  useProviderFacts,
} from "@/components/integrations/provider-facts"
import { HostConnectMenu } from "@/components/host-connect-menu"
import { vmConnectHost } from "@/lib/connect-host"
import { useHostAddresses } from "@/lib/host-addresses"
import { natAddressRows } from "@/components/nat-addresses"
import { SSHHostKeysPanel } from "@/components/monitoring/ssh-host-keys-panel"

const OMIT_DEVICE = ["device" as const]

export const Route = createFileRoute("/virtual-machines/$id")({
  component: VmDetail,
  // Typed so other pages can deep-link a tab (the MAC pages point at
  // Components); useUrlTab validates the value itself.
  // `?sensor=` opens that PRTG sensor's panel on the Sensors tab.
  validateSearch: (
    s: Record<string, unknown>
  ): {
    tab?: string
    sensor?: string
    state?: string
    line?: number
  } & ReturnType<typeof vulnTabSearch> => ({
    // The Vulnerabilities tab's filters.
    ...vulnTabSearch(s),
    ...(typeof s.tab === "string" ? { tab: s.tab } : {}),
    // The Config tab at a line of the configuration.
    ...lineSearch(s.line),
    ...(typeof s.sensor === "string" ? { sensor: s.sensor } : {}),
    // The monitoring bar's filter, on the Monitoring and Sensors tabs.
    ...(typeof s.state === "string" && s.state ? { state: s.state } : {}),
  }),
})

/** Memory in MB → "x GB" when an even multiple of 1024, else "x MB". */
function formatMemory(mb: number): string {
  if (mb >= 1024 && mb % 1024 === 0) return `${mb / 1024} GB`
  return `${mb} MB`
}

function VmDetail() {
  const { id } = Route.useParams()
  const qc = useQueryClient()
  const vm = useQuery({
    queryKey: ["virtual-machine", id],
    queryFn: () => api<VirtualMachine>(`/api/virtual-machines/${id}/`),
    // Opened from the VM list: its row draws the page at once, and the
    // detail read fills in the tab counts when it lands.
    placeholderData: () =>
      listRowFromCache<VirtualMachine>(qc, ["virtual-machines"], id),
  })
  if (vm.isPending) return <Loading />
  if (vm.isError)
    return (
      <div className="p-6">
        <QueryError error={vm.error} />
      </div>
    )
  // A list row stands in until the detail read lands, and a table row only
  // carries what its columns asked for: the lists the page walks may be
  // missing from it.
  const data = vm.isPlaceholderData
    ? { ...vm.data, disks: vm.data.disks ?? [], tags: vm.data.tags ?? [] }
    : vm.data
  return <VmDetailBody vm={data} />
}

function VmDetailBody({ vm }: { vm: VirtualMachine }) {
  const { canDo } = useMe()
  const canEdit = canDo("virtualmachine", "change")
  const canDelete = canDo("virtualmachine", "delete")
  const software = useSoftwareSummary({ kind: "vm", id: vm.id })
  const [tab, setTab] = useUrlTab<
    | "overview"
    | "ips"
    | "components"
    | "services"
    | "software"
    | "flows"
    | "routing"
    | "monitoring"
    | "sensors"
    | "snmp"
    | "certificates"
    | "config"
    | "packages"
    | "updates"
    | "vulnerabilities"
    | "documents"
    | "journal"
    | "history"
  >("overview")
  const flows = useFlowCount({ kind: "vm", id: vm.id })
  const vuln = useVulnSettings()
  const drift = useVmDrift(vm.id, vm.drift_count > 0)
  const pkgs = usePackagesTab("virtual_machine", vm.id)
  const found = useHostFindings({ kind: "virtual_machine", id: vm.id })
  // Where the provider says SSH listens, unless it is the usual port.
  const rentedPort = useProviderFacts({ virtual_machine: vm.id }).data?.facts
    .port
  const sshPort = rentedPort === 22 ? undefined : rentedPort
  const nav = useNavigate()
  const [deleting, setDeleting] = useState<VirtualMachine | null>(null)
  const openDelete = useCallback(() => setDeleting(vm), [vm])
  // PRTG's sensors get a tab once PRTG has a device for this VM; the links
  // come back empty while the integration is off.
  const prtgLinks = usePrtgLinks({ virtual_machine: vm.id })
  // With the integration on, the tab also says what PRTG will do: planned,
  // excluded, or what is missing.
  const prtgOn = usePrtgEnabled()
  const hasPrtg = (prtgLinks.data ?? []).length > 0 || prtgOn
  const search = Route.useSearch()
  const openSensor = search.sensor
  const selectSensor = useCallback(
    (sensor: string | null) =>
      nav({
        to: "/virtual-machines/$id",
        params: { id: vm.id },
        search: { ...search, sensor: sensor ?? undefined },
        replace: true,
      }),
    [nav, search, vm.id]
  )
  const setStateFilter = useCallback(
    (state: string | null) =>
      nav({
        to: "/virtual-machines/$id",
        params: { id: vm.id },
        search: { ...search, state: state ?? undefined },
        replace: true,
      }),
    [nav, search, vm.id]
  )
  const goBack = useCallback(
    () => nav({ to: "/virtual-machines", search: { device: undefined } }),
    [nav]
  )

  return (
    <DetailShell
      backTo="/virtual-machines"
      backLabel="Virtual machines"
      title={vm.name}
      presence={{ type: "virtualmachine", id: vm.id }}
      edit={
        canEdit && (
          <EditButton to="/virtual-machines/$id/edit" params={{ id: vm.id }} />
        )
      }
      exports={<SpecSheetMenuItems kind="vm" id={vm.id} />}
      actions={
        <>
          <HostConnectMenu host={{ ...vmConnectHost(vm), sshPort }} />
          {vm.intended && canDo("virtualmachine", "provision") && (
            <VmProvisionButton vm={vm} />
          )}
        </>
      }
      remove={canDelete && <DeleteButton onClick={openDelete} />}
      hero={
        <DetailHero
          title={vm.name}
          badges={
            <>
              <StatusBadge status={vm.status} />
              <PowerBadge
                state={vm.power_state}
                status={vm.status}
                missingSince={vm.missing_since}
                source={vm.synced_from}
              />
              <ObjectViolationBadge type="virtualmachine" id={vm.id} />
              {vm.intended && (
                <Badge variant="outline" className="gap-1 text-[10px]">
                  <Target className="h-3 w-3" />
                  Intended
                </Badge>
              )}
              <MonitoringHeaderBadge target={{ virtual_machine: vm.id }} />
              <HostVulnBadge
                summary={vm.vulnerability_summary}
                kind="virtual_machine"
                id={vm.id}
              />
              {vm.synced_from && (
                <Link
                  to="/virtualization-sources/$id"
                  params={{ id: vm.synced_from_id! }}
                >
                  <Badge variant="outline" className="gap-1 text-[10px]">
                    <RefreshCw className="h-3 w-3" />
                    {vm.synced_from}
                  </Badge>
                </Link>
              )}
              {vm.drift_count > 0 && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Badge
                      variant="warning"
                      className="gap-1 text-[10px]"
                      asChild
                    >
                      <button
                        type="button"
                        onClick={() => setTab("components")}
                      >
                        <GitCompareArrows className="h-3 w-3" />
                        {vm.drift_count} drift
                      </button>
                    </Badge>
                  </TooltipTrigger>
                  <TooltipContent variant="panel">
                    {drift.length > 0
                      ? `Differs from the hypervisor: ${drift
                          .map((r) => r.field)
                          .join(", ")}`
                      : "Differs from the hypervisor"}
                  </TooltipContent>
                </Tooltip>
              )}
            </>
          }
          tags={
            vm.tags.length > 0 && (
              <TagList tags={vm.tags} listTo="/virtual-machines" />
            )
          }
          description={vm.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "ips", label: "IPs", count: vm.ip_count },
        {
          value: "components",
          label: "Components",
          // Same amber dot devices use for component drift - this is the same
          // question ("does what we hold match the real thing?"), so it should
          // look the same.
          marker: vm.drift_count > 0 && <DriftDot />,
          count: vm.interface_count,
        },
        { value: "monitoring", label: "Checks", group: "Monitoring" },
        ...(hasPrtg
          ? [
              {
                value: "sensors",
                label: "Sensors",
                group: "Monitoring",
                count: linkedSensorCount(prtgLinks.data) || undefined,
              },
            ]
          : []),
        { value: "snmp", label: "SNMP", group: "Monitoring" },
        {
          value: "services",
          label: "Services",
          group: "Monitoring",
          count: vm.service_count || undefined,
          found: found.services.length,
        },
        {
          value: "routing",
          label: "Routing",
          group: "Connections",
          count: vm.routing_count || undefined,
        },
        ...(canDo("applicationflow", "view")
          ? [
              {
                value: "flows",
                label: "Flows",
                group: "Connections",
                count: flows || undefined,
              },
            ]
          : []),
        {
          value: "software",
          label: "Installed",
          group: "Software",
          // The Overview card's query is live after an edit on the tab; the
          // payload's figure stands in until it lands.
          count: (software.data?.count ?? vm.install_count) || undefined,
          found: found.software.length,
        },
        ...(pkgs.show
          ? [
              {
                value: "packages",
                label: "Packages",
                group: "Software",
                count: pkgs.count,
              },
            ]
          : []),
        ...(pkgs.updates.show
          ? [
              {
                value: "updates",
                label: "Updates",
                group: "Software",
                count: pkgs.updates.count,
              },
            ]
          : []),
        ...(vuln.enabled
          ? [
              {
                value: "vulnerabilities",
                label: "Vulnerabilities",
                group: "Software",
                count: vm.vulnerability_summary?.open || undefined,
              },
            ]
          : []),
        { value: "config", label: "Config", group: "Software" },
        { value: "access", label: "Logins", group: "Access" },
        {
          value: "certificates",
          label: "Certificates",
          group: "Access",
          count: vm.certificate_count,
        },
        {
          value: "documents",
          label: "Documents",
          group: RECORDS,
          count: vm.document_count,
        },
        { value: "journal", label: "Journal", group: RECORDS },
        { value: "history", label: "Change log", group: RECORDS },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <div className="mb-6 empty:hidden">
          <FindingsNotice host={{ kind: "virtual_machine", id: vm.id }} />
        </div>
        <VmOverview vm={vm} onTab={setTab} />
      </DetailTab>
      <DetailTab value="ips">
        <AssignedIpsPane
          scope={{
            kind: "vm",
            vmId: vm.id,
            vmName: vm.name,
            slots: { primary: vm.primary_ip?.id },
          }}
          canAddIp={canDo("ipaddress", "add")}
          canAssignIp={canDo("ipaddress", "change")}
          canChangeDevice={false}
        />
      </DetailTab>
      <DetailTab value="components">
        <div className="space-y-6">
          {vm.drift_count > 0 && (
            <VmDriftCard vmId={vm.id} intended={vm.intended} />
          )}
          <VMInterfacesPane vmId={vm.id} vmName={vm.name} />
        </div>
      </DetailTab>
      <DetailTab value="routing">
        <RoutingPanel owner={{ kind: "vm", id: vm.id, name: vm.name }} />
      </DetailTab>
      <DetailTab value="access">
        <DeviceCredentialsCard host={{ ...vmConnectHost(vm), sshPort }} />
      </DetailTab>
      <DetailTab value="config">
        <div className="space-y-6">
          <VmConfigBackups vmId={vm.id} />
          <ConfigContextPanel endpoint="virtual-machines" id={vm.id} />
        </div>
      </DetailTab>
      <DetailTab value="services">
        <div className="space-y-6">
          <ServicesPane parent={{ kind: "vm", id: vm.id }} />
          <HostFindings findings={found.services} />
        </div>
      </DetailTab>
      <DetailTab value="software">
        <div className="space-y-6">
          <InstalledSoftwarePane parent={{ kind: "vm", id: vm.id }} />
          <HostFindings findings={found.software} />
        </div>
      </DetailTab>
      <DetailTab value="flows">
        <ApplicationFlowPane scope={{ kind: "vm", id: vm.id }} />
      </DetailTab>
      <DetailTab value="monitoring">
        <div className="mb-6 empty:hidden">
          <MonitoredAddressSection
            scope={{ virtual_machine: vm.id }}
            omit={OMIT_DEVICE}
            atLeast={2}
            empty=""
          />
        </div>
        {vm.primary_ip ? (
          <IpMonitoring
            ip={{
              id: vm.primary_ip.id,
              ip_address: vm.primary_ip.ip_address,
            }}
            named
            state={search.state}
            onState={setStateFilter}
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            Set a primary IP for this VM to monitor it.{" "}
            <Link
              to="/virtual-machines/$id/edit"
              params={{ id: vm.id }}
              className="link"
            >
              Edit VM
            </Link>
          </p>
        )}
        <div className="mt-6 empty:hidden">
          <PrtgMonitoringRow
            parent={{ virtual_machine: vm.id }}
            prtgSync={vm.prtg_sync}
            sensorsLink={(children, state) => (
              <Link
                to="/virtual-machines/$id"
                params={{ id: vm.id }}
                search={{ tab: "sensors", state }}
                className="inline-flex"
              >
                {children}
              </Link>
            )}
          />
        </div>
        <div className="mt-6">
          <ObjectSlaPanel objectType="api.virtualmachine" objectId={vm.id} />
        </div>
      </DetailTab>
      <DetailTab value="sensors">
        <PrtgSensorsTab
          parent={{ virtual_machine: vm.id }}
          selected={openSensor}
          onSelect={selectSensor}
          state={search.state}
          onState={setStateFilter}
        />
      </DetailTab>
      <DetailTab value="snmp">
        <VmSnmpCard vmId={vm.id} />
      </DetailTab>
      <DetailTab value="certificates">
        <div className="space-y-6">
          <CertificatesPanel objectType="api.virtualmachine" objectId={vm.id} />
          <SSHHostKeysPanel deviceId={vm.id} hostField="virtual_machine" />
        </div>
      </DetailTab>
      {pkgs.show && (
        <DetailTab value="packages">
          <PackagesTab kind="virtual_machine" id={vm.id} />
        </DetailTab>
      )}
      {pkgs.updates.show && (
        <DetailTab value="updates">
          <UpdatesTab kind="virtual_machine" id={vm.id} />
        </DetailTab>
      )}
      {vuln.enabled && (
        <DetailTab value="vulnerabilities">
          <VulnerabilitiesTab kind="virtual_machine" id={vm.id} />
        </DetailTab>
      )}
      <DetailTab value="documents">
        <ObjectDocuments objectType="api.virtualmachine" objectId={vm.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.virtualmachine" objectId={vm.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.virtualmachine" objectId={vm.id} />
      </DetailTab>

      <VmDeleteDialog
        vm={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

// The default "Overview" tab - VM facts in labelled cards with copy
// buttons on the technical strings, then custom fields.
function VmOverview({
  vm,
  onTab,
}: {
  vm: VirtualMachine
  onTab: (tab: "ips") => void
}) {
  const { overview: found } = useHostFindings({
    kind: "virtual_machine",
    id: vm.id,
  })
  const { humanIds } = useMe()
  const reached = useHostAddresses({ kind: "virtualmachine", id: vm.id })
  const vmRows: KvRow[] = [
    ...(humanIds && vm.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{vm.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    { label: "Name", value: mono(vm.name), copy: vm.name },
    {
      label: "Status",
      value: <StatusBadge status={vm.status} />,
    },
    ...(vm.power_state || vm.missing_since
      ? [
          {
            label: "Power",
            value: (
              <span className="flex items-center gap-2">
                <PowerBadge
                  state={vm.power_state}
                  status={vm.status}
                  missingSince={vm.missing_since}
                  source={vm.synced_from}
                />
                {vm.missing_since ? (
                  <span className="text-xs text-muted-foreground">
                    since <TimeCell iso={vm.missing_since} />
                  </span>
                ) : (
                  vm.power_state_at && (
                    <span className="text-xs text-muted-foreground">
                      as of <TimeCell iso={vm.power_state_at} />
                    </span>
                  )
                )}
              </span>
            ),
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Synced from",
      value: vm.synced_from ? (
        <Link
          to="/virtualization-sources/$id"
          params={{ id: vm.synced_from_id! }}
          className="link"
        >
          {vm.synced_from}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Role",
      value: (
        <CatalogCell
          value={vm.role}
          to="/device-roles/$id"
          params={vm.role ? { id: vm.role.id } : undefined}
        />
      ),
    },
    {
      label: "Platform",
      value: (
        <WithFound
          findings={found}
          place="platform"
          empty={
            !vm.platform &&
            !vm.software_version &&
            !found.some((f) => f.place === "software_version")
          }
        >
          <WithFound findings={found} place="software_version">
            <span className="inline-flex items-center gap-2">
              <PlatformCell platform={vm.platform} />
              <SoftwareVersionText version={vm.software_version} />
              <SoftwareVersionSourceText
                source={vm.software_version_source}
                seenAt={vm.software_version_seen_at}
              />
            </span>
          </WithFound>
        </WithFound>
      ),
    },
    ...(vm.software_target
      ? [
          {
            label: "Target version",
            value: <SoftwareTargetText target={vm.software_target} />,
          } satisfies KvRow,
        ]
      : []),
    // The platform's effective dates: entered, else its end-of-life mapping.
    ...(hasLifetime(vm.platform)
      ? [
          {
            label: "OS support",
            value: <LifecycleBar item={vm.platform} />,
          } satisfies KvRow,
        ]
      : []),
    ...(vm.os_updated_on
      ? [
          {
            label: "OS last updated",
            value: <OsUpdated day={vm.os_updated_on} />,
          } satisfies KvRow,
        ]
      : []),
    { label: "Description", value: vm.description || dash },
  ]
  const resourceRows: KvRow[] = [
    {
      label: "vCPUs",
      value: vm.vcpus != null ? <span className="num">{vm.vcpus}</span> : dash,
    },
    {
      label: "Memory",
      value:
        vm.memory_mb != null ? (
          <span className="num">{formatMemory(vm.memory_mb)}</span>
        ) : (
          dash
        ),
    },
    {
      label: "Disk",
      value:
        vm.disk_gb != null ? (
          <span className="num">{vm.disk_gb} GB</span>
        ) : (
          dash
        ),
    },
  ]
  const placementRows: KvRow[] = [
    {
      label: "Cluster",
      value: (
        <Link
          to="/clusters/$id"
          params={{ id: vm.cluster.id }}
          className="link"
        >
          {vm.cluster.name}
        </Link>
      ),
    },
    // The hypervisor's own grouping - a vApp, a pool, a folder. Only shown
    // when there is one; most estates do not group their VMs at all.
    ...(vm.group
      ? [
          {
            label: "Group",
            value: (
              <Link
                to="/vm-groups/$id"
                params={{ id: vm.group.id }}
                className="link"
              >
                {vm.group.name}
              </Link>
            ),
          },
        ]
      : []),
    {
      label: "Host device",
      value: vm.device ? (
        <Link to="/devices/$id" params={{ id: vm.device.id }} className="link">
          {vm.device.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Site",
      value: vm.site ? (
        <Link to="/sites/$id" params={{ id: vm.site.id }} className="link">
          {vm.site.name}
        </Link>
      ) : (
        dash
      ),
    },
  ]
  const managementRows: KvRow[] = [
    {
      label: "Primary IP",
      value: vm.primary_ip ? (
        <Link
          to="/ips/$id"
          params={{ id: vm.primary_ip.id }}
          className="link font-mono text-[13px]"
        >
          {vm.primary_ip.ip_address}
        </Link>
      ) : (
        dash
      ),
      copy: vm.primary_ip?.ip_address,
    },
    ...natAddressRows(reached.data),
    {
      label: "DNS name",
      value: (
        <WithFound findings={found} place="dns_name" empty>
          <DnsNameLink name={vm.primary_ip?.dns_name} />
        </WithFound>
      ),
      copy: vm.primary_ip?.dns_name || undefined,
    },
    {
      label: "IP addresses",
      value: (
        <button type="button" onClick={() => onTab("ips")} className="num link">
          {vm.ip_count ?? 0}
        </button>
      ),
    },
  ]
  const notify = vm.primary_ip ? { ip: vm.primary_ip.id } : undefined
  return (
    <div className="space-y-6">
      {vm.intended && vm.missing_since && (
        <div className="flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[13px]">
          <TriangleAlert className="h-4 w-4 shrink-0 text-amber-700 dark:text-amber-400" />
          <span>
            Intended, not present on any hypervisor since{" "}
            <TimeCell iso={vm.missing_since} />.
          </span>
        </div>
      )}
      <MonitoringBar
        target={{ virtual_machine: vm.id }}
        notify={notify}
        slot="banner"
      />
      <PinnedSensorsCard
        parent={{ virtual_machine: vm.id }}
        sensorLink={(sensor, children) => (
          <Link
            to="/virtual-machines/$id"
            params={{ id: vm.id }}
            search={{ tab: "sensors", sensor }}
            className="block h-full"
          >
            {children}
          </Link>
        )}
      />
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <div className="min-w-0 space-y-6">
          <KvCard title="Virtual machine" rows={vmRows} />
          <KvCard title="Placement" rows={placementRows} />
          <ProviderFactsCard target={{ virtual_machine: vm.id }} />
        </div>
        <div className="min-w-0 space-y-6">
          {/* All clear: one line beside the first card. */}
          <MonitoringBar
            target={{ virtual_machine: vm.id }}
            notify={notify}
            slot="compact"
          />
          <KvCard title="Resources" rows={resourceRows} />
          {hasBuild(vm) && <VmBuildCard vm={vm} />}
          <SoftwareSummaryCard parent={{ kind: "vm", id: vm.id }} />
          <DeviceProfilesCard host={{ kind: "vm", id: vm.id }} />
          <KvCard title="Management" rows={managementRows} />
        </div>
      </div>
      {vm.drift_count > 0 && (
        <VmDriftCard vmId={vm.id} intended={vm.intended} />
      )}
      <VmDisks vm={vm} />
      <VmTopologyCard
        vmId={vm.id}
        vmName={vm.name}
        syncedFromId={vm.synced_from_id}
      />
      <CustomFieldValues model="virtualmachine" values={vm.custom_fields} />
    </div>
  )
}
