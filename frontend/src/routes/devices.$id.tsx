import { useDerivedStackLinks } from "@/components/stack-link-row"
import { UpcomingMaintenancePanel } from "@/components/monitoring/upcoming-maintenance"
import { EAR_POSITION_LABELS } from "@/lib/rack-mount"
import { ExpectedOn } from "@/components/cells/expected-on"
import { WithFound } from "@/components/discovery/found-value"
import { PlatformCell } from "@/components/cells/platform-cell"
import {
  SoftwareVersionSourceText,
  SoftwareTargetText,
  SoftwareVersionText,
} from "@/components/cells/software-version-cell"
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useUrlSubTab, useUrlTab } from "@/lib/use-url-tab"
import {
  FollowDialog,
  useCanFollow,
} from "@/components/discovery/follow-dialog"
import { roomRows, useDevicePlacements } from "@/components/device-room-fields"
import { ShowOnFloorPlan } from "@/components/show-on-floor-plan"
import { HScroll } from "@/components/table-scroll"
import { PrintLabelMenuItem } from "@/components/print-label-button"
import { SpecSheetMenuItems } from "@/components/spec-sheet-button"
import { useObjectReportItem } from "@/components/object-report"
import { ShowOnSiteMap } from "@/components/show-on-site-map"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ChevronDown,
  CircuitBoard,
  Plus,
  RefreshCw,
  Truck,
  Waypoints,
  Cable as CableIcon,
} from "lucide-react"
import { DeviceOnTheWay, useOnTheWay } from "@/components/delivery-bits"
import { SendToSiteDialog } from "@/components/send-to-site-dialog"
import { useCallback, useContext, useEffect, useMemo, useState } from "react"
import { createPortal } from "react-dom"
import type { ColumnDef } from "@tanstack/react-table"
import { toast } from "sonner"

import { api, DEFAULT_DEVICE_FIELD_VISIBILITY } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { PROFILE_LABELS, fmtMm } from "@/lib/din-geometry"
import type {
  Device,
  Model3DEffective,
  DeviceType,
  DeviceFieldVisibility,
  IoDevice,
  Interface,
  Rack,
  SnmpDriftItem,
  VirtualChassis,
} from "@/lib/api"
import { RackElevation } from "@/components/rack-elevation"
import { DeviceCabinetCard } from "@/components/device-cabinet-card"
import { ObjectImages } from "@/components/object-images"
import { DeviceTypeImagePortsPane } from "@/components/device-type-image-ports-pane"
import { ObjectDocuments } from "@/components/object-documents"
import { Badge } from "@/components/ui/badge"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { TagList } from "@/components/cells/tag-list"
import { SiteCell } from "@/components/cells/site-cell"
import { RoomCell } from "@/components/cells/room-cell"
import {
  LifecycleBar,
  LifecycleFlag,
  hasLifetime,
} from "@/components/cells/lifecycle-cell"
import { DataTable, selectionColumn } from "@/components/data-table"
import { ComponentBulkBar } from "@/components/component-bulk-bar"
import { RefreshMacsButton } from "@/components/learned-macs-cell"
import {
  UPLINK_OPTIONS,
  learnedByInterface,
  uplinkFields,
  useDeviceMacs,
} from "@/lib/mac-tracking"
import type { UplinkMode } from "@/lib/mac-tracking"
import { MACSEC_CIPHER_OPTIONS } from "@/lib/macsec"
import { KvCard, mono, dash } from "@/components/kv-card"
import { Model3DCard } from "@/components/model-3d-card"
import { ModelViewerFrame } from "@/components/model-viewer-card"
import { usePreviewKind } from "@/lib/preview-kind"
import { DeviceProfilesCard } from "@/components/device-profiles-card"
import {
  SoftwareSummaryCard,
  useSoftwareSummary,
} from "@/components/software-summary-card"
import {
  PortUtilizationCard,
  type PortKind,
} from "@/components/port-utilization-card"
import {
  CABLE_STATES,
  cableStateMatches,
  type CableState,
} from "@/lib/cable-state"
import { CabledFilterChips } from "@/components/cabled-filter"
import { cableState } from "@/lib/cable-state"
import type { KvRow } from "@/components/kv-card"
import {
  EditButton,
  DeleteButton,
  CloneMenuItem,
} from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { RECORDS } from "@/lib/tab-groups"
import { Section } from "@/components/ui/section"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { CustomFieldValues } from "@/components/custom-field-display"
import { DnsNameLink } from "@/components/cells/dns-name-link"
import { QueryError } from "@/components/query-error"
import { usePlannedChangeMap } from "@/components/planning/planned-change-badge"
import { PendingFieldsProvider } from "@/lib/pending-fields"
import { DeviceDeleteDialog } from "@/components/device-delete-dialog"
import { DeviceLocateButton } from "@/components/device-locate"
import { DeviceSyncTypeDialog } from "@/components/device-sync-type-dialog"
import { StatusBadge } from "@/components/status-badge"
import { ColorBadge } from "@/components/cells/color-badge"
import { ObjectViolationBadge } from "@/components/compliance/violation-badge"
import {
  DeviceDriftBadge,
  DriftDot,
  hasComponentDrift,
  useDeviceDrift,
} from "@/components/monitoring/device-drift-badge"
import { ContactsPanel } from "@/components/contacts-panel"
import { CertificatesPanel } from "@/components/monitoring/certificates-panel"
import { SSHHostKeysPanel } from "@/components/monitoring/ssh-host-keys-panel"
import { ConfigContextPanel } from "@/components/config-context-panel"
import { DeviceConfigRender } from "@/components/device-config-render"
import { DeviceDeployPanel } from "@/components/device-deploy-panel"
import { lineSearch } from "@/components/compliance/use-config-marks"
import { DeviceConfiguration } from "@/components/device-configuration"
import { DeviceInventoryPanel } from "@/components/device-inventory-panel"
import { DeviceHardwareHealth } from "@/components/device-hardware-health"
import { useDateFormat } from "@/lib/datetime"
import { choiceLabel, useDcimChoices } from "@/lib/use-dcim-choices"
import { CoolingMethodText } from "@/components/cells/cooling-cell"
import {
  CoverageSummary,
  DeviceCoverageCard,
} from "@/components/device-coverage-card"
import {
  FaceplateLegend,
  FaceplateView,
  useHasImagePorts,
  useObservedPorts,
  useSavedFaceplate,
} from "@/components/device-faceplate"
import { useLegendCollector } from "@/components/speed-scale"
import { DeviceBaysPane } from "@/components/device-bays-pane"
import { DeviceInventoryPane } from "@/components/device-inventory-pane"
import {
  AntennaSummary,
  DeviceAntennasPane,
  useDeviceAntennas,
} from "@/components/device-antennas-pane"
import { DeviceModulesPane } from "@/components/device-modules-pane"
import { useView3d, view3dSearch } from "@/lib/use-view-3d"
import type { View3dSearch } from "@/lib/use-view-3d"
import {
  DeviceFrontPortsPane,
  DeviceRearPortsPane,
} from "@/components/device-ports-pane"
import {
  AddActionsContext,
  BarSlotContext,
  type AddAction,
} from "@/components/device-add-actions"
import {
  StackInterfacesTable,
  useStackInterfaces,
} from "@/components/vc-stack-interfaces"
import { DeviceConsolePane } from "@/components/device-console-pane"
import { DevicePowerPane } from "@/components/device-power-pane"
import { DeviceCoolingPane } from "@/components/device-cooling-pane"
import { DeviceUpsCard } from "@/components/device-ups-card"
import { DeviceCoolingPathCard } from "@/components/device-cooling-path-card"
import { portTint } from "@/components/cable-status-control"
import {
  buildInterfaceColumns,
  DEVICE_INTERFACE_COLUMNS,
  buildInterfaceActionColumns,
  nestInterfaces,
  type NestedInterface,
} from "@/components/columns/interface-columns"
import { useCatalystDeviceRows } from "@/components/catalyst/device-row"
import { useServiceNowDeviceRows } from "@/components/servicenow/device-row"
import { Loading } from "@/components/loading"
import { apiErrorToast } from "@/lib/api-toast"
import { listRowFromCache } from "@/lib/list-row-cache"
import { invalidatePortCounts } from "@/lib/port-utilization"
import { DeviceMiniTopology } from "@/components/device-mini-topology"
import { MiniMap } from "@/components/site-map/mini-map"
import { DeviceTunnelsCard } from "@/components/device-tunnels-card"
import {
  InterfaceTraceDialog,
  type TraceTarget,
} from "@/components/interface-trace-dialog"
import {
  DeviceArpCard,
  DeviceLldpCard,
  DeviceSnmpCard,
} from "@/components/device-snmp-card"
import { DeviceRedfishCard } from "@/components/device-redfish-card"
import { DeviceSensorsCard } from "@/components/device-sensors-card"
import { DeviceDriftCard } from "@/components/device-drift-card"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import {
  DeviceDependenciesTab,
  useDeviceDependencyIds,
} from "@/components/device-dependencies/device-dependencies-tab"
import { JournalPanel } from "@/components/audit/journal-panel"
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
import { RoutingPanel } from "@/components/routing/device-routing-panel"
import { DeviceChecksPanel } from "@/components/monitoring/device-checks-panel"
import { ExplainedBy } from "@/components/monitoring/explained-by"
import {
  MonitoringBar,
  MonitoringHeaderBadge,
} from "@/components/monitoring/monitoring-bar"
import { AssignIpDialog } from "@/components/assign-ip-dialog"
import { AssignedIpsPane } from "@/components/assigned-ips-pane"
import type { AssignIpTarget } from "@/components/assign-ip-dialog"
import { useListCount } from "@/lib/use-list-count"
import { useMe, objCan } from "@/lib/use-me"
import { ioDeviceText } from "@/lib/io-systems"
import { IoSystemsPane, useIoSystems } from "@/components/io-systems-pane"
import { canStartCable } from "@/lib/cable-rights"
import { setPortLabelsShown, usePortLabelsShown } from "@/lib/port-labels-pref"
import { Switch } from "@/components/ui/switch"
import { ProviderFactsCard } from "@/components/integrations/provider-facts"
import { HostConnectMenu } from "@/components/host-connect-menu"
import { deviceConnectHost } from "@/lib/connect-host"
import { useHostAddresses } from "@/lib/host-addresses"
import { natAddressRows } from "@/components/nat-addresses"
import { DeviceCredentialsCard } from "@/components/device-credentials-card"
import { ObjectSlaPanel } from "@/components/monitoring/sla-add"
import {
  PrtgSensorsTab,
  linkedSensorCount,
  usePrtgLinks,
} from "@/components/prtg/sensors-tab"
import { usePrtgEnabled } from "@/components/prtg/group-picker"
import { naturalCompare } from "@/lib/natural-sort"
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

const DEVICE_TABS = [
  "overview",
  "ips",
  "components",
  "photo-ports",
  "io-systems",
  "monitoring",
  "sensors",
  "snmp",
  "services",
  "dependencies",
  "software",
  "flows",
  "routing",
  "certificates",
  "contacts",
  "access",
  "config",
  "documents",
  "packages",
  "updates",
  "vulnerabilities",
  "journal",
  "history",
] as const
type DeviceTab = (typeof DEVICE_TABS)[number]

// Retired tab values and the tab that holds their content now, so old links
// and pinned defaults keep landing on it. Images moved into Documents.
const DEVICE_TAB_ALIASES: Readonly<Record<string, DeviceTab>> = {
  images: "documents",
}

// The sub-tab strip inside the Components tab. Declared here (not just where
// the strip renders) so the route can validate `?sub=` and a typed `Link`
// elsewhere can deep-link one.
const DEVICE_COMPONENT_SUBS = [
  "interfaces",
  "console",
  "power",
  "cooling",
  "front-ports",
  "rear-ports",
  "hardware",
] as const
type DeviceComponentSub = (typeof DEVICE_COMPONENT_SUBS)[number]

export const Route = createFileRoute("/devices/$id")({
  // `?tab=components` deep-links a tab, `?sub=power` the sub-tab inside it
  // (e.g. a trace's front/rear port → Components → Hardware). Both are
  // allow-listed here, so an unknown value never becomes part of the route's
  // search and the page falls back to its default instead of an empty pane.
  validateSearch: (
    s: Record<string, unknown>
  ): {
    tab?: DeviceTab
    sub?: DeviceComponentSub
    cabled?: CableState
    sensor?: string
    state?: string
    send?: boolean
    line?: number
  } & View3dSearch &
    ReturnType<typeof vulnTabSearch> => ({
    // The open view of the 3D model.
    ...view3dSearch(s),
    // The Vulnerabilities tab's filters.
    ...vulnTabSearch(s),
    ...(typeof s.tab === "string" && DEVICE_TABS.includes(s.tab as DeviceTab)
      ? { tab: s.tab as DeviceTab }
      : typeof s.tab === "string" && Object.hasOwn(DEVICE_TAB_ALIASES, s.tab)
        ? { tab: DEVICE_TAB_ALIASES[s.tab] }
        : {}),
    ...(typeof s.sub === "string" &&
    DEVICE_COMPONENT_SUBS.includes(s.sub as DeviceComponentSub)
      ? { sub: s.sub as DeviceComponentSub }
      : {}),
    // The Config tab at a line of the configuration.
    ...lineSearch(s.line),
    // The utilization card's drill-down: pre-filter port tables by state.
    ...(typeof s.cabled === "string" &&
    CABLE_STATES.includes(s.cabled as CableState)
      ? { cabled: s.cabled as CableState }
      : {}),
    // A PRTG sensor whose panel the Sensors tab opens.
    ...(typeof s.sensor === "string" ? { sensor: s.sensor } : {}),
    // The monitoring bar's filter: `problem` or one state, on the
    // Monitoring tab's addresses and the Sensors tab's cards.
    ...(typeof s.state === "string" && s.state ? { state: s.state } : {}),
    // Add device's "Send to another site": the dialog opens on arrival.
    ...(s.send === true || s.send === "true" ? { send: true } : {}),
  }),
  component: DeviceDetail,
})

function DeviceDetail() {
  const { id } = Route.useParams()
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["device", id],
    queryFn: () => api<Device>(`/api/devices/${id}/`),
    // Opened from the device list: its row draws the page at once, and the
    // detail read fills in the tab counts and the stack when it lands.
    placeholderData: () => listRowFromCache<Device>(qc, ["devices"], id),
  })
  if (q.isPending) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  // A list row stands in until the detail read lands, and a table row only
  // carries what its columns asked for.
  const data = q.isPlaceholderData
    ? { ...q.data, tags: q.data.tags ?? [] }
    : q.data
  return <Body device={data} />
}

function Body({ device: d }: { device: Device }) {
  const nav = useNavigate()
  const { canDo } = useMe()
  // Prefer the object's constraint-aware per-object flag, fall back to type-level.
  const canEdit = objCan(d, "change", canDo("device", "change"))
  const canDelete = objCan(d, "delete", canDo("device", "delete"))
  const [deleting, setDeleting] = useState<Device | null>(null)
  const [syncingType, setSyncingType] = useState(false)
  const mayFollow = useCanFollow()
  const canFollow = mayFollow && canEdit
  const [following, setFollowing] = useState(false)
  // The I/O systems it controls (#570). With none the tab shows only once
  // opened from the menu, which is where the first one is added.
  const canViewIo = canDo("iosystem", "view")
  const ioSystems = useIoSystems({ controller: d.id }, canViewIo)
  const ioCount = ioSystems.data?.count ?? 0
  const canAddIo =
    canViewIo && canDo("iosystem", "add") && ioSystems.isSuccess && !ioCount
  const canSend = canDo("delivery", "add") && !!d.site
  // On its way already: the menu opens that delivery instead.
  const onTheWay = useOnTheWay("device", d.id, canSend)
  const search = Route.useSearch()
  const sendParam = search.send
  const [sending, setSendingState] = useState(!!sendParam && canSend)
  const setSending = (open: boolean) => {
    setSendingState(open)
    if (!open && sendParam)
      nav({
        to: "/devices/$id",
        params: { id: d.id },
        search: { ...search, send: undefined },
        replace: true,
      })
  }
  const report = useObjectReportItem("device", d.id, d.name)
  // The hook reads `?tab=` itself; seeding the *default* from the URL made
  // re-clicking the active tab clear the param and bounce you to Overview.
  const [tab, setTab] = useUrlTab<DeviceTab>(
    "overview",
    "tab",
    DEVICE_TABS,
    DEVICE_TAB_ALIASES
  )
  // The device's Change log also holds its dependencies' (#450).
  const dependencyIds = useDeviceDependencyIds(
    d.id,
    tab === "history" && canDo("devicedependency", "view")
  )
  const flows = useFlowCount({ kind: "device", id: d.id })
  // The links of its own; those further up and down open from the tree.
  const dependencies = useListCount(
    ["device-dependencies", "device", d.id],
    `/api/device-dependencies/?device=${d.id}`,
    canDo("devicedependency", "view")
  )
  const vuln = useVulnSettings()
  const pkgs = usePackagesTab("device", d.id)
  // Shared with the header badge and the drift inbox - one request, and the
  // tab markers can never disagree with what the inbox lists.
  const deviceDrift = useDeviceDrift(d.id)
  // The Overview's Software card query, live after an edit on the tab; the
  // payload's figure stands in until it lands.
  const software = useSoftwareSummary({ kind: "device", id: d.id })
  const found = useHostFindings({ kind: "device", id: d.id })
  const goBack = useCallback(() => nav({ to: "/devices" }), [nav])
  // PRTG's sensors get a tab once PRTG has a device for this one; the links
  // come back empty while the integration is off.
  const prtgLinks = usePrtgLinks({ device: d.id })
  // With the integration on, the tab also says what PRTG will do: planned,
  // excluded, or what is missing.
  const prtgOn = usePrtgEnabled()
  const hasPrtg = (prtgLinks.data ?? []).length > 0 || prtgOn
  const openSensor = search.sensor
  const selectSensor = useCallback(
    (sensor: string | null) =>
      nav({
        to: "/devices/$id",
        params: { id: d.id },
        search: { ...search, sensor: sensor ?? undefined },
        replace: true,
      }),
    [nav, search, d.id]
  )
  const setStateFilter = useCallback(
    (state: string | null) =>
      nav({
        to: "/devices/$id",
        params: { id: d.id },
        search: { ...search, state: state ?? undefined },
        replace: true,
      }),
    [nav, search, d.id]
  )

  return (
    <DetailShell
      backTo="/devices"
      backLabel="Devices"
      title={<span className="font-mono">{d.name}</span>}
      presence={{ type: "device", id: d.id }}
      edit={
        canEdit && <EditButton to="/devices/$id/edit" params={{ id: d.id }} />
      }
      actions={
        <>
          <ShowOnFloorPlan
            deviceId={d.id}
            rackId={d.rack?.id}
            cabinetId={d.cabinet?.id}
            siteMap={{
              deviceId: d.id,
              hasCoords: d.latitude != null && d.longitude != null,
            }}
          />
          <HostConnectMenu host={deviceConnectHost(d)} />
          {/* The beacon lights the model's BEACON LED: offered where the
              device draws a model. */}
          {d.model_3d_effective && (
            <DeviceLocateButton
              deviceId={d.id}
              locate={d.locate}
              canChange={canEdit}
            />
          )}
        </>
      }
      exports={
        <>
          <SpecSheetMenuItems kind="device" id={d.id} />
          {report.item}
          <PrintLabelMenuItem
            objectType="device"
            ids={[d.id]}
            deviceTypeId={d.device_type?.id}
            roleId={d.role?.id}
            siteId={d.site?.id}
          />
        </>
      }
      more={
        (canDo("device", "add") ||
          (canEdit && d.device_type) ||
          canSend ||
          canFollow ||
          canAddIo) && (
          <>
            {canFollow && (
              <DropdownMenuItem
                writes="POST /api/discovery/follow/"
                onSelect={() => setFollowing(true)}
              >
                <Waypoints className="h-3.5 w-3.5" /> Follow neighbours
              </DropdownMenuItem>
            )}
            {canAddIo && (
              <DropdownMenuItem onSelect={() => setTab("io-systems")}>
                <CircuitBoard className="h-3.5 w-3.5" /> I/O systems
              </DropdownMenuItem>
            )}
            {canSend &&
              (onTheWay ? (
                <DropdownMenuItem
                  onSelect={() =>
                    void nav({
                      to: "/deliveries/$id",
                      params: { id: onTheWay.id },
                    })
                  }
                >
                  <Truck className="h-3.5 w-3.5" /> Open delivery
                </DropdownMenuItem>
              ) : (
                <DropdownMenuItem
                  writes="POST /api/deliveries/send/"
                  onSelect={() => setSending(true)}
                >
                  <Truck className="h-3.5 w-3.5" /> Send to site
                </DropdownMenuItem>
              ))}
            {canDo("device", "add") && (
              <CloneMenuItem to="/devices/new" search={{ clone: d.id }} />
            )}
            {canEdit && d.device_type && (
              // Re-applies the device type's component templates.
              <OutsideSet
                what="A sync from the type"
                className="block [&>*]:w-full"
              >
                {(blocked) => (
                  <DropdownMenuItem
                    writes="POST /api/devices/{}/sync-from-type/"
                    disabled={blocked}
                    onSelect={() => setSyncingType(true)}
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> Sync from type
                  </DropdownMenuItem>
                )}
              </OutsideSet>
            )}
          </>
        )
      }
      remove={canDelete && <DeleteButton onClick={() => setDeleting(d)} />}
      hero={
        <DetailHero
          title={d.name}
          image={d.device_type?.iso_image}
          mono
          badges={
            <>
              <ObjectViolationBadge type="device" id={d.id} />
              <DeviceDriftBadge deviceId={d.id} prominent />
              {/* The planned-change pill renders in the DetailShell header,
                  route-derived - same as every other detail page. */}
            </>
          }
          subtitle={
            <>
              <StatusBadge status={d.status} />
              <MonitoringHeaderBadge target={{ device: d.id }} />
              <DeviceOnTheWay deviceId={d.id} />
              <HostVulnBadge
                summary={d.vulnerability_summary}
                kind="device"
                id={d.id}
              />
              {d.virtual_chassis && (
                <Badge variant="secondary" asChild>
                  <Link
                    to="/virtual-chassis/$id"
                    params={{ id: d.virtual_chassis.id }}
                  >
                    Stack: {d.virtual_chassis.name}
                    {d.vc_position != null && ` · pos ${d.vc_position}`}
                    {d.virtual_chassis.is_master && " · master"}
                  </Link>
                </Badge>
              )}
              {d.station && (
                <Badge variant="secondary" asChild>
                  <Link to="/stations/$id" params={{ id: d.station.id }}>
                    {d.station.is_controller
                      ? `Controller of ${d.station.name}`
                      : `Slot ${d.station.slot} of ${d.station.name}`}
                  </Link>
                </Badge>
              )}
            </>
          }
          tags={
            d.tags.length > 0 && <TagList tags={d.tags} listTo="/devices" />
          }
          description={d.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "ips", label: "IPs", count: d.ip_count },
        {
          value: "components",
          label: "Components",
          group: "Components",
          marker: hasComponentDrift(deviceDrift) && <DriftDot />,
          count:
            (d.interface_count || 0) +
              (d.hardware_count || 0) +
              (d.console_count || 0) +
              (d.power_count || 0) +
              (d.cooling_count || 0) +
              (d.front_port_count || 0) +
              (d.rear_port_count || 0) || undefined,
        },
        // Only when the type has a rack-face photo to place markers on.
        ...(d.device_type?.front_image || d.device_type?.rear_image
          ? [
              {
                value: "photo-ports",
                label: "Photo ports",
                group: "Components",
              },
            ]
          : []),
        // The values stay as they were, so every ?tab= link keeps landing;
        // a label that said the same as its group says what the tab holds.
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
        {
          value: "snmp",
          label: "SNMP",
          group: "Monitoring",
          marker: deviceDrift.length > 0 && <DriftDot />,
        },
        {
          value: "services",
          label: "Services",
          group: "Monitoring",
          count: d.service_count || undefined,
          found: found.services.length,
        },
        {
          value: "routing",
          label: "Routing",
          group: "Connections",
          count: d.routing_count || undefined,
        },
        ...(canDo("devicedependency", "view")
          ? [
              {
                value: "dependencies",
                label: "Dependencies",
                count: dependencies || undefined,
                group: "Connections",
              },
            ]
          : []),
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
        ...(canViewIo && (ioCount > 0 || tab === "io-systems")
          ? [
              {
                value: "io-systems",
                label: "I/O systems",
                group: "Connections",
                count: ioCount || undefined,
              },
            ]
          : []),
        {
          value: "software",
          label: "Installed",
          group: "Software",
          count: (software.data?.count ?? d.install_count) || undefined,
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
                count: d.vulnerability_summary?.open || undefined,
              },
            ]
          : []),
        { value: "config", label: "Config", group: "Software" },
        { value: "access", label: "Logins", group: "Access" },
        {
          value: "certificates",
          label: "Certificates & keys",
          group: "Access",
          count: d.certificate_count || undefined,
        },
        {
          value: "contacts",
          label: "Contacts",
          group: RECORDS,
          count: d.contact_count || undefined,
        },
        {
          value: "documents",
          label: "Documents",
          group: RECORDS,
          // Images sit at the top of this tab.
          count: (d.image_count || 0) + (d.document_count || 0) || undefined,
        },
        { value: "journal", label: "Journal", group: RECORDS },
        { value: "history", label: "Change log", group: RECORDS },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as DeviceTab)}
    >
      <DetailTab value="overview">
        <div className="mb-6 empty:hidden">
          <UpcomingMaintenancePanel objectType="device" objectId={d.id} />
        </div>
        <div className="mb-6 empty:hidden">
          <FindingsNotice host={{ kind: "device", id: d.id }} />
        </div>
        {/* Marks any attribute a task plans to change, so the Overview says
            "this value might change soon" where the value actually is. */}
        <PendingFieldsProvider objectType="api.device" objectId={d.id}>
          <DeviceOverview device={d} onTab={setTab} />
        </PendingFieldsProvider>
      </DetailTab>
      <DetailTab value="monitoring">
        <div className="space-y-6">
          <DeviceChecksPanel deviceId={d.id} prtgSync={d.prtg_sync} />
          <ObjectSlaPanel objectType="api.device" objectId={d.id} />
        </div>
      </DetailTab>
      <DetailTab value="sensors">
        <PrtgSensorsTab
          parent={{ device: d.id }}
          selected={openSensor}
          onSelect={selectSensor}
          state={search.state}
          onState={setStateFilter}
        />
      </DetailTab>
      <DetailTab value="snmp">
        <div className="space-y-6">
          {/* Full width, because the content genuinely is: the system facts,
              the nine-column interface table, and drift rows that carry their
              own per-row actions. */}
          <DeviceSnmpCard deviceId={d.id} />
          <DeviceDriftCard deviceId={d.id} />
          {/* Everything narrow pairs up two-across from lg - the two
              three-column observed tables, then the hardware-health
              collectors. Auto-placement closes the row when a device reports
              no LLDP/ARP (those cards render nothing), so sensors and the BMC
              still sit side by side. */}
          <div className="grid items-start gap-6 lg:grid-cols-2">
            <DeviceLldpCard deviceId={d.id} />
            <DeviceArpCard deviceId={d.id} />
            <DeviceSensorsCard
              deviceId={d.id}
              deviceTypeId={d.device_type?.id}
            />
            <DeviceRedfishCard deviceId={d.id} />
          </div>
        </div>
      </DetailTab>
      <DetailTab value="access">
        <div className="space-y-6">
          <DeviceCredentialsCard host={deviceConnectHost(d)} />
        </div>
      </DetailTab>
      <DetailTab value="config">
        <div className="space-y-6">
          <DeviceConfiguration deviceId={d.id} deviceName={d.name} />
          <DeviceConfigRender
            deviceId={d.id}
            roleId={d.role?.id}
            bound={d.config_template}
          />
          <ConfigContextPanel endpoint="devices" id={d.id} />
          <DeviceInventoryPanel deviceId={d.id} />
          <DeviceDeployPanel
            deviceId={d.id}
            deviceName={d.name}
            roleId={d.role?.id}
          />
        </div>
      </DetailTab>
      <DetailTab value="ips">
        <AssignedIpsPane
          scope={{
            kind: "device",
            deviceId: d.id,
            deviceName: d.name,
            slots: {
              primary: d.primary_ip?.id,
              secondary: d.secondary_ip?.id,
              oob: d.oob_ip?.id,
            },
          }}
          canAddIp={canDo("ipaddress", "add")}
          canAssignIp={canDo("ipaddress", "change")}
          canChangeDevice={canDo("device", "change")}
        />
      </DetailTab>
      <DetailTab value="components" bare>
        <DeviceComponents
          device={d}
          canSync={canEdit}
          canAddInterface={canDo("interface", "add")}
          canEditInterface={canDo("interface", "change")}
          canAddIp={canDo("ipaddress", "add")}
          canAssignIp={canDo("ipaddress", "change")}
        />
      </DetailTab>
      <DetailTab value="photo-ports">
        <DevicePhotoPortsTab device={d} />
      </DetailTab>
      {canViewIo && (
        <DetailTab value="io-systems">
          <IoSystemsPane
            scope={{ controller: d.id }}
            controllerId={d.id}
            siteId={d.site?.id}
          />
        </DetailTab>
      )}
      <DetailTab value="services">
        <div className="space-y-6">
          <ServicesPane
            parent={{ kind: "device", id: d.id }}
            parentHasPrimaryIp={!!d.primary_ip}
          />
          <HostFindings findings={found.services} />
        </div>
      </DetailTab>
      <DetailTab value="dependencies">
        <DeviceDependenciesTab device={{ id: d.id, name: d.name }} />
      </DetailTab>
      <DetailTab value="software">
        <div className="space-y-6">
          <InstalledSoftwarePane parent={{ kind: "device", id: d.id }} />
          <HostFindings findings={found.software} />
        </div>
      </DetailTab>
      <DetailTab value="flows">
        <ApplicationFlowPane scope={{ kind: "device", id: d.id }} />
      </DetailTab>
      <DetailTab value="routing">
        <RoutingPanel owner={{ kind: "device", id: d.id, name: d.name }} />
      </DetailTab>
      <DetailTab value="certificates">
        <div className="space-y-6">
          <CertificatesPanel objectType="api.device" objectId={d.id} />
          <SSHHostKeysPanel deviceId={d.id} />
        </div>
      </DetailTab>
      <DetailTab value="contacts">
        <ContactsPanel objectType="api.device" objectId={d.id} />
      </DetailTab>
      <DetailTab value="documents">
        <div className="space-y-6">
          <ObjectImages apiBase={`/api/devices/${d.id}`} objectType="device" />
          <ObjectDocuments
            objectType="api.device"
            objectId={d.id}
            inheritedFrom={
              d.device_type
                ? {
                    objectType: "api.devicetype",
                    objectId: d.device_type.id,
                    label: "From device type",
                  }
                : undefined
            }
          />
        </div>
      </DetailTab>
      {pkgs.show && (
        <DetailTab value="packages">
          <PackagesTab kind="device" id={d.id} />
        </DetailTab>
      )}
      {pkgs.updates.show && (
        <DetailTab value="updates">
          <UpdatesTab kind="device" id={d.id} />
        </DetailTab>
      )}
      {vuln.enabled && (
        <DetailTab value="vulnerabilities">
          <VulnerabilitiesTab kind="device" id={d.id} />
        </DetailTab>
      )}
      <DetailTab value="journal">
        <JournalPanel objectType="api.device" objectId={d.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel
          objectType="api.device"
          objectId={d.id}
          relatedIds={dependencyIds}
        />
      </DetailTab>

      <DeviceDeleteDialog
        device={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
      {d.device_type && (
        <DeviceSyncTypeDialog
          deviceId={d.id}
          deviceName={d.name}
          deviceTypeName={d.device_type.name}
          open={syncingType}
          onOpenChange={setSyncingType}
        />
      )}
      {report.dialog}
      {following && (
        <FollowDialog
          device={{ id: d.id, name: d.name }}
          onClose={() => setFollowing(false)}
        />
      )}
      {sending && (
        <SendToSiteDialog
          rows={[{ id: d.id, kind: "device", name: d.name }]}
          fromSiteId={d.site?.id}
          onClose={() => setSending(false)}
        />
      )}
    </DetailShell>
  )
}

// The default "Overview" tab - the device's facts laid out in labelled
// cards, then custom fields, then the monitoring summary.
// Consolidated "Components" tab: interfaces, console, power and hardware
// (bays/modules/inventory/ports) grouped under one compact sub-tab strip,
// mirroring the device-type page (minus the template helper text).
function DeviceComponents({
  device: d,
  canSync,
  canAddInterface,
  canEditInterface,
  canAddIp,
  canAssignIp,
}: {
  device: Device
  canSync: boolean
  canAddInterface: boolean
  canEditInterface: boolean
  canAddIp: boolean
  canAssignIp: boolean
}) {
  const { cabled } = Route.useSearch()
  // In the URL (`?sub=power`), so a sub-tab is linkable and survives a reload,
  // back/forward, and leaving the Components tab and coming back.
  const [sub, setSub] = useUrlSubTab<DeviceComponentSub>(
    "interfaces",
    DEVICE_COMPONENT_SUBS
  )
  // Adds published by the mounted sub-pane(s), surfaced right-aligned in the bar.
  const [addMap, setAddMap] = useState<Record<string, AddAction[]>>({})
  const registerAdd = useCallback<(key: string, actions: AddAction[]) => void>(
    (key, actions) => {
      setAddMap((m) => {
        if (actions.length === 0) {
          if (!(key in m)) return m
          const next = { ...m }
          delete next[key]
          return next
        }
        return { ...m, [key]: actions }
      })
    },
    []
  )
  const barAdds = useMemo(() => Object.values(addMap).flat(), [addMap])
  // The bar's right-aligned action area - panes with a richer toolbar
  // (Interfaces) portal their buttons here so everything sits in one strip.
  const [barSlot, setBarSlot] = useState<HTMLDivElement | null>(null)
  return (
    <AddActionsContext.Provider value={registerAdd}>
      {/* Sub-tab bar as a flush full-width strip (matches the main tab strip),
          then the pane content padded below - the parent DetailTab is `bare` so
          there's no headroom above the bar. */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {/* min-w-0 on this root: without it the flex child grows to its widest
          table and drags the whole page sideways on laptop widths (#132) -
          wide content must scroll inside its own containers instead. */}
        {/* The bar wraps when the sub-tabs and the actions don't fit one row,
            so neither the switcher nor Add interface is squeezed or clipped
            out of reach on a narrow window. */}
        <div className="flex min-h-10 min-w-0 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 px-4 py-1 shadow-[inset_0_-1px_0_var(--border)] lg:px-6">
          <SegmentedTabs
            wrap
            value={sub}
            onValueChange={setSub}
            items={[
              {
                value: "interfaces",
                label: "Interfaces",
                count: d.interface_count,
              },
              {
                value: "console",
                label: "Console",
                count: d.console_count || undefined,
              },
              {
                value: "power",
                label: "Power",
                count: d.power_count || undefined,
              },
              {
                value: "cooling",
                label: "Cooling",
                count: d.cooling_count || undefined,
              },
              {
                value: "front-ports",
                label: "Front ports",
                count: d.front_port_count || undefined,
              },
              {
                value: "rear-ports",
                label: "Rear ports",
                count: d.rear_port_count || undefined,
              },
              {
                value: "hardware",
                label: "Hardware",
                count: d.hardware_count || undefined,
              },
            ]}
          />
          <div
            ref={setBarSlot}
            className="ml-auto flex flex-wrap items-center justify-end gap-2"
          >
            {barAdds.length === 1 ? (
              <Button
                size="sm"
                disabled={barAdds[0].disabled}
                onClick={barAdds[0].onClick}
              >
                <Plus className="h-3.5 w-3.5" /> {barAdds[0].label}
              </Button>
            ) : barAdds.length > 1 ? (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button size="sm">
                    <Plus className="h-3.5 w-3.5" /> Add
                    <ChevronDown className="h-3.5 w-3.5" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {barAdds.map((a, i) => (
                    <DropdownMenuItem
                      key={i}
                      disabled={a.disabled}
                      onSelect={a.onClick}
                    >
                      {a.label}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            ) : null}
          </div>
        </div>
        <BarSlotContext.Provider value={barSlot}>
          {/* A flex column, so a single-table pane (Interfaces, Front
              ports, Rear ports) can fill it and keep its header in view. */}
          <div className="flex min-h-0 flex-1 flex-col overflow-auto p-4 lg:p-6">
            {sub === "interfaces" && (
              <DeviceInterfacesPane
                deviceId={d.id}
                virtualChassis={d.virtual_chassis}
                canAdd={canAddInterface}
                canEdit={canEditInterface}
                canSync={canSync}
                canAddIp={canAddIp}
                canAssignIp={canAssignIp}
              />
            )}
            {sub === "console" && <DeviceConsolePane deviceId={d.id} />}
            {sub === "power" && <DevicePowerPane deviceId={d.id} />}
            {sub === "cooling" && <DeviceCoolingPane deviceId={d.id} />}
            {sub === "front-ports" && (
              <DeviceFrontPortsPane deviceId={d.id} initialCabled={cabled} />
            )}
            {sub === "rear-ports" && (
              <DeviceRearPortsPane deviceId={d.id} initialCabled={cabled} />
            )}
            {sub === "hardware" && (
              <div className="space-y-8">
                <DeviceBaysPane deviceId={d.id} />
                <DeviceModulesPane
                  deviceId={d.id}
                  modelBays={d.model_3d_effective?.bays}
                />
                <DeviceAntennasPane deviceId={d.id} />
                <DeviceInventoryPane deviceId={d.id} />
              </div>
            )}
          </div>
        </BarSlotContext.Provider>
      </div>
    </AddActionsContext.Provider>
  )
}

function DeviceOverview({
  device: d,
  onTab,
}: {
  device: Device
  onTab: (tab: "ips" | "components" | "routing") => void
}) {
  const { humanIds, canDo } = useMe()
  const { overview: found } = useHostFindings({ kind: "device", id: d.id })
  const reached = useHostAddresses({ kind: "device", id: d.id })
  const nav = useNavigate({ from: "/devices/$id" })
  const ioMemberships = useQuery({
    queryKey: ["io-devices", "device", d.id],
    queryFn: () => apiAll<IoDevice>(`/api/io-devices/?device=${d.id}`),
    enabled: canDo("iosystem", "view"),
  })
  // Hovered utilization-card state - lights matching ports on the panel.
  const [portGlow, setPortGlow] = useState<CableState | null>(null)
  const openPorts = (state: CableState | null, kind: PortKind) => {
    void nav({
      search: (prev) => ({
        ...prev,
        tab: "components",
        sub:
          kind === "interfaces"
            ? "interfaces"
            : kind === "front_ports"
              ? "front-ports"
              : "rear-ports",
        ...(state ? { cabled: state } : { cabled: undefined }),
      }),
    })
  }
  // Admin-controlled field visibility - falls back to documented defaults if
  // the endpoint isn't up yet (404) or the request fails.
  const visibilityQuery = useQuery({
    queryKey: ["device-field-visibility"],
    queryFn: () => api<DeviceFieldVisibility>("/api/device-fields/"),
    staleTime: 10 * 60_000,
    retry: false,
  })
  const visibility = visibilityQuery.data ?? DEFAULT_DEVICE_FIELD_VISIBILITY
  const { formatDate } = useDateFormat()
  const choices = useDcimChoices()

  // How many VMs run on this device (a hypervisor host). One cheap count -
  // page_size=1 and read the total.
  const hostedVmsQuery = useQuery({
    queryKey: ["device-hosted-vms", d.id],
    queryFn: () =>
      api<{ count: number }>(
        `/api/virtual-machines/?device=${d.id}&page_size=1`
      ),
    staleTime: 60_000,
  })
  const hostedVms = hostedVmsQuery.data?.count ?? 0

  const deviceRows: KvRow[] = [
    { label: "Name", value: mono(d.name), copy: d.name },
    {
      label: "Status",
      value: <StatusBadge status={d.status} />,
    },
    {
      label: "Role",
      value: d.role ? (
        <Link to="/device-roles/$id" params={{ id: d.role.id }}>
          <ColorBadge name={d.role.name} color={d.role.color || undefined} />
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Platform",
      value: (
        <WithFound
          findings={found}
          place="platform"
          empty={
            !d.platform &&
            !d.effective_platform &&
            !d.software_version &&
            !found.some((f) => f.place === "software_version")
          }
        >
          <WithFound findings={found} place="software_version">
            {d.platform ? (
              <span className="inline-flex items-center gap-2">
                <PlatformCell platform={d.platform} />
                <LifecycleFlag state={d.platform.lifecycle_state} />
                <SoftwareVersionText version={d.software_version} />
                <SoftwareVersionSourceText
                  source={d.software_version_source}
                  seenAt={d.software_version_seen_at}
                />
              </span>
            ) : d.effective_platform ? (
              // No platform of its own - inherited from the device type.
              <span className="inline-flex items-center gap-2">
                {d.effective_platform.name}
                <span className="text-[11px] text-muted-foreground">
                  (from type)
                </span>
                <SoftwareVersionText version={d.software_version} />
                <SoftwareVersionSourceText
                  source={d.software_version_source}
                  seenAt={d.software_version_seen_at}
                />
              </span>
            ) : d.software_version ? (
              <span className="inline-flex items-center gap-2">
                <SoftwareVersionText version={d.software_version} />
                <SoftwareVersionSourceText
                  source={d.software_version_source}
                  seenAt={d.software_version_seen_at}
                />
              </span>
            ) : (
              dash
            )}
          </WithFound>
        </WithFound>
      ),
    },
    ...(d.software_target
      ? [
          {
            label: "Target version",
            value: <SoftwareTargetText target={d.software_target} />,
          } satisfies KvRow,
        ]
      : []),
    // Its effective dates: entered, else the end-of-life mapping (#436).
    ...(hasLifetime(d.platform)
      ? [
          {
            label: "OS support",
            value: <LifecycleBar item={d.platform} />,
          } satisfies KvRow,
        ]
      : []),
    ...(d.os_updated_on
      ? [
          {
            label: "OS last updated",
            value: <OsUpdated day={d.os_updated_on} />,
          } satisfies KvRow,
        ]
      : []),
    { label: "Description", value: d.description || dash },
    ...(visibility.comments
      ? [
          {
            label: "Comments",
            value: d.comments ? (
              <span className="whitespace-pre-wrap">{d.comments}</span>
            ) : (
              dash
            ),
          } satisfies KvRow,
        ]
      : []),
  ]
  const antennas = useDeviceAntennas(d.id).data?.results ?? []
  const hardwareRows: KvRow[] = [
    // Health of the serial-tracked parts, up front - a failed disk used to be
    // invisible until you drilled into Components → Hardware.
    {
      label: "Parts",
      value: <DeviceHardwareHealth deviceId={d.id} />,
    },
    // RF facts for anything with antennas - an AP's gain, bands and
    // connector read here instead of two tabs down.
    ...(antennas.length > 0
      ? [
          {
            label: "Antennas",
            value: (
              <Link
                to="/devices/$id"
                params={{ id: d.id }}
                search={{ tab: "components", sub: "hardware" }}
                className="link"
              >
                <AntennaSummary antennas={antennas} />
              </Link>
            ),
          } satisfies KvRow,
        ]
      : []),
    ...(humanIds && d.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{d.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Type",
      value: d.device_type ? (
        <span className="inline-flex items-center gap-2">
          <Link
            to="/device-types/$id"
            params={{ id: d.device_type.id }}
            className="link"
          >
            {d.device_type.name}
          </Link>
          <LifecycleFlag state={d.device_type.lifecycle_state} />
        </span>
      ) : (
        dash
      ),
    },
    ...(hasLifetime(d.device_type)
      ? [
          {
            label: "Hardware support",
            value: <LifecycleBar item={d.device_type} />,
          } satisfies KvRow,
        ]
      : []),
    // Support & warranty coverage (#421), next to the vendor lifecycle.
    {
      label: "Support coverage",
      value: <CoverageSummary deviceId={d.id} status={d.coverage?.status} />,
    },
    {
      label: "Serial number",
      value: (
        <WithFound
          findings={found}
          place="serial_number"
          empty={!d.serial_number}
        >
          {mono(d.serial_number)}
        </WithFound>
      ),
      copy: d.serial_number || undefined,
    },
    {
      label: "Asset tag",
      value: mono(d.asset_tag),
      copy: d.asset_tag || undefined,
    },
    {
      label: "Warranty end",
      value: d.warranty_end ? (
        <span className="num">{formatDate(d.warranty_end)}</span>
      ) : (
        dash
      ),
    },
    // What is on its way; blank on most devices, so shown only when set.
    ...(d.expected_on || d.arrival
      ? [
          {
            label: "Expected on",
            value: <ExpectedOn date={d.expected_on} arrival={d.arrival} />,
          } satisfies KvRow,
        ]
      : []),
    ...(d.order_ref
      ? [
          {
            label: "Order reference",
            value: mono(d.order_ref),
            copy: d.order_ref,
          } satisfies KvRow,
        ]
      : []),
    { label: "Height", value: <span className="num">{d.u_height} U</span> },
    // The body size, W × H × D: its own, else its type's - what floor
    // plans and the 3D room size it by.
    ...(d.effective_width_mm != null ||
    d.effective_height_mm != null ||
    d.effective_depth_mm != null
      ? [
          {
            label: "Size",
            value: (
              <span className="inline-flex items-center gap-2">
                <span className="num">
                  {[
                    d.effective_width_mm,
                    d.effective_height_mm,
                    d.effective_depth_mm,
                  ]
                    .map((v) => (v != null ? fmtMm(v) : "–"))
                    .join(" × ")}{" "}
                  mm
                </span>
                {d.width_mm == null &&
                  d.height_mm == null &&
                  d.depth_mm == null && (
                    <span className="text-[11px] text-muted-foreground">
                      (from type)
                    </span>
                  )}
              </span>
            ),
          } satisfies KvRow,
        ]
      : []),
    ...(visibility.airflow
      ? [
          {
            label: "Airflow",
            value: d.effective_airflow ? (
              <span className="inline-flex items-center gap-2">
                {choiceLabel(choices.airflow, d.effective_airflow)}
                {/* No airflow of its own - inherited from the device type. */}
                {!d.airflow && (
                  <span className="text-[11px] text-muted-foreground">
                    (from type)
                  </span>
                )}
              </span>
            ) : (
              dash
            ),
          } satisfies KvRow,
        ]
      : []),
    ...(visibility.cooling_method && d.effective_cooling_method
      ? [
          {
            label: "Cooling",
            value: (
              <span className="inline-flex items-center gap-2">
                <CoolingMethodText value={d.effective_cooling_method} />
                {/* Its own, else its type's - whose blank reads as air (#434). */}
                {!d.cooling_method && (
                  <span className="text-[11px] text-muted-foreground">
                    (from type)
                  </span>
                )}
              </span>
            ),
          } satisfies KvRow,
        ]
      : []),
  ]
  // A station's module, or a DIN device that could head one (#570).
  const stationRows: KvRow[] | null = d.station
    ? [
        {
          label: "Station",
          value: (
            <Link
              to="/stations/$id"
              params={{ id: d.station.id }}
              className="link"
            >
              {d.station.name}
            </Link>
          ),
        },
        { label: "Slot", value: <span className="num">{d.station.slot}</span> },
        {
          label: "Role",
          value: d.station.is_controller ? "Controller" : "Module",
        },
      ]
    : d.din_rail && canDo("station", "add")
      ? [
          {
            label: "Station",
            value: (
              <Link
                to="/stations/new"
                search={{ controller: d.id }}
                className="link"
              >
                New station
              </Link>
            ),
          },
        ]
      : null
  // The I/O systems it is a device in (#570), each a link to its
  // controller's tab.
  const io = ioMemberships.data?.results ?? []
  const ioRows: KvRow[] = [
    {
      label: "I/O device",
      value: (
        <div className="grid gap-1">
          {io.map((m) => (
            <span key={m.id} className="inline-flex items-baseline gap-2">
              {m.io_system.controller ? (
                <Link
                  to="/devices/$id"
                  params={{ id: m.io_system.controller.id }}
                  search={{ tab: "io-systems" }}
                  className="link whitespace-nowrap"
                >
                  {ioDeviceText(m)}
                </Link>
              ) : (
                <Link
                  to="/io-systems/$id"
                  params={{ id: m.io_system.id }}
                  className="link whitespace-nowrap"
                >
                  {ioDeviceText(m)}
                </Link>
              )}
              {m.device_name && (
                <span className="font-mono text-xs text-muted-foreground">
                  {m.device_name}
                </span>
              )}
            </span>
          ))}
        </div>
      ),
    },
  ]
  const placements = (useDevicePlacements(d.id).data?.results ?? []).filter(
    (t) => t.floor_plan
  )
  const locationRows: KvRow[] = [
    {
      label: "Site",
      value: <SiteCell site={d.site} />,
      copy: d.site?.name || undefined,
    },
    ...(visibility.location
      ? [
          {
            label: "Location",
            value: d.location ? (
              <Link
                to="/locations/$id"
                params={{ id: d.location.id }}
                className="link"
              >
                {d.location.name}
              </Link>
            ) : (
              dash
            ),
          } satisfies KvRow,
          {
            label: "Room",
            value: <RoomCell room={d.room} />,
            copy: d.room?.name || undefined,
          } satisfies KvRow,
        ]
      : []),
    // A device sits in a rack or a cabinet, never both: a cabinet's rail
    // and offset stand where a rack's unit and face do.
    // One on a floor plan and in neither says how it is mounted there.
    ...(d.cabinet
      ? cabinetRows(d, d.cabinet)
      : d.rack || !placements.length
        ? rackRows(d)
        : []),
    ...roomRows(placements),
    ...(visibility.latitude || visibility.longitude
      ? [
          {
            label: "Coordinates",
            value:
              (visibility.latitude && d.latitude) ||
              (visibility.longitude && d.longitude) ? (
                <span className="font-mono text-[13px]">
                  {visibility.latitude ? (d.latitude ?? "-") : "-"},{" "}
                  {visibility.longitude ? (d.longitude ?? "-") : "-"}
                </span>
              ) : (
                dash
              ),
          } satisfies KvRow,
        ]
      : []),
  ]
  const serviceNowRows = useServiceNowDeviceRows(d.id)
  const catalystRows = useCatalystDeviceRows(d.id)
  const managementRows: KvRow[] = [
    ...serviceNowRows,
    ...catalystRows,
    // The visibility flag declutters tenants that don't use clusters - but a
    // SET cluster is real information and always shows (#54): standing on an
    // ESXi host's page you must be able to see and reach its cluster.
    ...(visibility.cluster || d.cluster
      ? [
          {
            label: "Cluster",
            value: d.cluster ? (
              <Link
                to="/clusters/$id"
                params={{ id: d.cluster.id }}
                className="link"
              >
                {d.cluster.name}
              </Link>
            ) : (
              dash
            ),
          } satisfies KvRow,
        ]
      : []),
    // VMs running ON this device - present only when it actually hosts some,
    // so a plain switch's page doesn't grow a permanent empty row.
    ...(hostedVms > 0
      ? [
          {
            label: "Virtual machines",
            value: (
              <Link
                to="/virtual-machines"
                search={{ device: d.id }}
                className="link num"
              >
                {hostedVms} hosted
              </Link>
            ),
          } satisfies KvRow,
        ]
      : []),
    // The VM this device runs as - a virtual router modelled as a device.
    ...(d.backing_vm
      ? [
          {
            label: "Backing VM",
            value: (
              <Link
                to="/virtual-machines/$id"
                params={{ id: d.backing_vm.id }}
                className="link"
              >
                {d.backing_vm.name}
              </Link>
            ),
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Config template",
      value: d.config_template?.resolved ? (
        <span>
          {d.config_template.own?.name ?? d.config_template.resolved.name}
          {!d.config_template.own && (
            <span className="text-muted-foreground"> (from role/platform)</span>
          )}
        </span>
      ) : (
        dash
      ),
    },
    {
      label: "Primary IP",
      value: d.primary_ip ? (
        <Link
          to="/ips/$id"
          params={{ id: d.primary_ip.id }}
          className="link font-mono text-[13px]"
        >
          {d.primary_ip.ip_address}
        </Link>
      ) : (
        dash
      ),
      copy: d.primary_ip?.ip_address || undefined,
    },
    ...natAddressRows(reached.data),
    {
      label: "DNS name",
      value: (
        <WithFound findings={found} place="dns_name" empty>
          <DnsNameLink name={d.primary_ip?.dns_name} />
        </WithFound>
      ),
      copy: d.primary_ip?.dns_name || undefined,
    },
    {
      label: "IP addresses",
      value: (
        <button type="button" onClick={() => onTab("ips")} className="num link">
          {d.ip_count}
        </button>
      ),
    },
    {
      label: "Interfaces",
      value: (
        <button
          type="button"
          onClick={() => onTab("components")}
          className="num link"
        >
          {d.interface_count}
        </button>
      ),
    },
    ...(d.routing_count
      ? [
          {
            label: "Routing",
            value: (
              <button
                type="button"
                onClick={() => onTab("routing")}
                className="num link"
              >
                {d.routing_count}
              </button>
            ),
          },
        ]
      : []),
  ]
  // The Panel (photo / rendered / bare) is pinned top-right and kept in view
  // The Panel shows when the device has ports or its type carries a rack-face
  // photo. When it does, the overview is two explicit columns so the Panel can
  // sit at the top of the second column (half-width - readable) rather than
  // wherever a balanced masonry would drop it.
  const photo = !!(d.device_type?.front_image || d.device_type?.rear_image)
  // The 3D model is one of the Panel card's views (its default when there is
  // no photo), so the overview stays two columns.
  const model = d.model_3d_effective ?? null
  const showPanel = d.interface_count > 0 || photo || !!model

  const locationMap = d.latitude !== null && d.longitude !== null && (
    <div className="rounded-lg border border-border bg-card">
      <div className="flex items-center justify-between border-b border-border px-4 py-2">
        <h2 className="text-sm font-semibold">Location</h2>
        <div className="flex items-center gap-1.5">
          <ShowOnSiteMap deviceId={d.id} hasCoords />
          <ShowOnFloorPlan
            deviceId={d.id}
            rackId={d.rack?.id}
            cabinetId={d.cabinet?.id}
          />
        </div>
      </div>
      <div className="h-64 overflow-hidden rounded-b-lg">
        <MiniMap className="h-full w-full" focusDeviceId={d.id} />
      </div>
    </div>
  )

  // All clear, the monitoring card is one line in the grid, beside the
  // first attribute card.
  const monitoringCompact = (
    <MonitoringBar
      target={{ device: d.id }}
      notify={{ device: d.id }}
      slot="compact"
    />
  )

  const attributeCards = (
    <>
      <KvCard title="Device" rows={deviceRows} />
      <KvCard title="Management" rows={managementRows} />
      <KvCard title="Hardware" rows={hardwareRows} />
      <ProviderFactsCard target={{ device: d.id }} />
      <DeviceCoverageCard
        deviceId={d.id}
        expected={(d.coverage?.contracts ?? 0) > 0}
      />
      <SoftwareSummaryCard parent={{ kind: "device", id: d.id }} />
      <DeviceProfilesCard host={{ kind: "device", id: d.id }} />
      {d.has_ups && <DeviceUpsCard deviceId={d.id} />}
      {(d.cooling_count ?? 0) > 0 && <DeviceCoolingPathCard deviceId={d.id} />}
      <KvCard title="Location" rows={locationRows} />
      {stationRows && <KvCard title="Station" rows={stationRows} />}
      {io.length > 0 && <KvCard title="I/O" rows={ioRows} />}
      <Model3DCard
        kind="devices"
        id={d.id}
        own={d.model_3d ?? null}
        farUrl={d.model_3d_far ?? null}
        scan={d.model_3d_scan ?? null}
        inherited={
          d.model_3d_effective?.source === "type" &&
          !d.model_3d_effective.generated
            ? d.model_3d_effective
            : null
        }
        generated={
          d.model_3d_effective?.generated
            ? { url: d.model_3d_effective.url }
            : null
        }
        fit={d.model_3d_fit ?? "auto"}
        up={d.model_3d_up ?? "y"}
        front={d.model_3d_front ?? "+z"}
        canEdit={objCan(d, "change", canDo("device", "change"))}
        queryKey={["device", d.id]}
        typeId={d.device_type?.id ?? null}
        ownImagePorts={d.image_ports ?? null}
        deviceModel={d.model_3d_effective ?? null}
      />
      <CustomFieldValues
        model="device"
        values={d.custom_fields}
        layout="cards"
      />
    </>
  )

  return (
    <div className="space-y-6">
      {/* Monitoring first: with problems, full width above the cards. */}
      <MonitoringBar
        target={{ device: d.id }}
        notify={{ device: d.id }}
        slot="banner"
      />
      <ExplainedBy deviceId={d.id} />
      <PinnedSensorsCard
        parent={{ device: d.id }}
        sensorLink={(sensor, children) => (
          <Link
            to="/devices/$id"
            params={{ id: d.id }}
            search={{ tab: "sensors", sensor }}
            className="block h-full"
          >
            {children}
          </Link>
        )}
      />

      <>
        {showPanel ? (
          // Two columns: attributes left, the Panel at the top of the right
          // column (then the map / topology / rack under it).
          <div className="grid items-start gap-6 lg:grid-cols-2">
            <div className="min-w-0 space-y-6">{attributeCards}</div>
            <div className="min-w-0 space-y-6">
              {monitoringCompact}
              <DeviceFrontPanel device={d} glow={portGlow} model={model} />
              <PortUtilizationCard
                deviceId={d.id}
                onHoverState={setPortGlow}
                onPick={openPorts}
                expected={d.interface_count > 0}
              />
              {locationMap}
              <DeviceMiniTopology deviceId={d.id} />
              <DeviceTunnelsCard deviceId={d.id} />
              <DeviceRackCard device={d} />
              <DeviceCabinetCard device={d} />
            </div>
          </div>
        ) : (
          // No panel - the original auto-balanced masonry.
          <div className="columns-1 gap-6 lg:columns-2 [&>*]:mb-6 [&>*]:break-inside-avoid">
            {monitoringCompact}
            {attributeCards}
            <PortUtilizationCard
              deviceId={d.id}
              onHoverState={setPortGlow}
              onPick={openPorts}
              expected={d.interface_count > 0}
            />
            {locationMap}
            <DeviceMiniTopology deviceId={d.id} />
            <DeviceTunnelsCard deviceId={d.id} />
            <DeviceRackCard device={d} />
            <DeviceCabinetCard device={d} />
          </div>
        )}
      </>
    </div>
  )
}

/** The Location card's rack rows: the rack, the unit and the face. */
function rackRows(d: Device): KvRow[] {
  return [
    {
      label: "Rack",
      value: d.rack ? (
        <Link to="/racks/$id" params={{ id: d.rack.id }} className="link">
          {d.rack.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Position",
      value:
        d.position != null ? (
          <span className="num">
            U{d.position}
            {d.rack_width === "half" && (
              <span className="text-muted-foreground">
                {" "}
                · {d.rack_side || "left"} half
              </span>
            )}
          </span>
        ) : (
          dash
        ),
    },
    { label: "Face", value: d.face || dash },
    ...(d.rack_mount && d.position != null
      ? [
          {
            label: "Ears",
            value: d.rack_mount.ears
              ? EAR_POSITION_LABELS[d.rack_mount.position || "front"]
              : "None",
          },
        ]
      : []),
  ]
}

/** The Location card's cabinet rows: the cabinet, the rail and the offset
 * from the rail's left end. */
function cabinetRows(
  d: Device,
  cabinet: NonNullable<Device["cabinet"]>
): KvRow[] {
  return [
    {
      label: "Cabinet",
      value: (
        <Link to="/cabinets/$id" params={{ id: cabinet.id }} className="link">
          {cabinet.name}
        </Link>
      ),
    },
    {
      label: "Rail",
      value: d.din_rail ? (
        <span>
          {d.din_rail.label}
          <span className="text-muted-foreground">
            {" "}
            · {PROFILE_LABELS[d.din_rail.profile]}
          </span>
        </span>
      ) : (
        dash
      ),
    },
    {
      label: "Offset",
      value:
        d.din_offset_mm != null ? (
          <span className="num">{fmtMm(d.din_offset_mm)} mm</span>
        ) : (
          dash
        ),
    },
  ]
}

/** Where the device physically sits - its rack drawn with this device
 * highlighted, front and rear side by side (compact). Hidden for unracked
 * devices. */
function DeviceRackCard({ device }: { device: Device }) {
  const rackId = device.rack?.id
  const q = useQuery({
    queryKey: ["rack", rackId],
    queryFn: () => api<Rack>(`/api/racks/${rackId}/`),
    enabled: !!rackId,
    staleTime: 60_000,
  })
  if (!rackId || device.position == null) return null
  const title = (
    <span>
      Rack ·{" "}
      <Link to="/racks/$id" params={{ id: rackId }} className="link">
        {device.rack!.name}
      </Link>
    </span>
  )
  // Known from the device: the card holds its place while the rack loads.
  if (q.isPending)
    return (
      <Section title={title} boxed>
        <Loading />
      </Section>
    )
  if (!q.data) return null
  return (
    <Section title={title}>
      <HScroll className="flex gap-6 pb-1" label="Rack faces">
        {(["front", "rear"] as const).map((face) => (
          <div key={face} className="flex flex-col items-center gap-1.5">
            <span className="text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
              {face}
            </span>
            <RackElevation
              rack={q.data}
              face={face}
              mode="names"
              highlightDeviceId={device.id}
              showHeader={false}
              scale={0.42}
            />
          </div>
        ))}
      </HScroll>
    </Section>
  )
}

/** The device drawn as hardware - its ports laid out at mm-true scale,
 * colored by state/speed. Uses the device type's saved faceplate layout when
 * one exists (with a Front/Rear toggle when the layout has a rear side);
 * hidden when the device has no physical interfaces. Beside a photo, the
 * device's 3D model is its "3D" view; which leads follows `previewKind`
 * (the photo, unless the reader last picked 3D). */
type PanelView = "photo" | "rendered" | "bare" | "model"

function DeviceFrontPanel({
  device,
  glow,
  model = null,
}: {
  device: Device
  glow?: CableState | null
  /** The model to offer as the "3D" view; null: none. */
  model?: Model3DEffective | null
}) {
  const deviceId = device.id
  const dt = device.device_type
  const frontImg = dt?.front_image ?? ""
  const rearImg = dt?.rear_image ?? ""
  const hasTypeImage = !!frontImg || !!rearImg
  const [side, setSide] = useState<"front" | "rear">("front")
  const [view, setFaceView] = useState<PanelView>("photo")
  const [lead, setLead] = usePreviewKind("device", {
    photo: hasTypeImage,
    model,
    // A generated model (#544) is offered, never the first view.
    modelLeads: !model?.generated,
    // The Rendered schematic is a view beside the model too.
    other: device.interface_count > 0,
  })
  // A link to a view of the model leads with the model.
  const view3d = useView3d()
  const linked = !!model?.views?.some((v) => v.id === view3d.openView)
  const setView = (v: PanelView) => {
    if (v !== "model" && linked) view3d.onOpenView(null)
    setLead(v === "model" ? "model" : "photo")
    if (v !== "model") setFaceView(v)
  }
  const { faceplatePortLabels } = useMe()
  const portLabelsShown = usePortLabelsShown()
  const q = useQuery({
    queryKey: ["device-interfaces", deviceId],
    queryFn: () =>
      api<ListResp<Interface>>(`/api/devices/${deviceId}/interfaces/`),
  })
  // Live SNMP overlay - read-only observed facts on top of the intent.
  const observed = useObservedPorts(deviceId)
  const savedDoc = useSavedFaceplate(dt?.id)
  // Photo faceplate wins when the type has an image + placed port markers.
  const usePhoto = useHasImagePorts(dt?.id)
  // The panel tells the legend which colours it drew - a disk-bay photo panel
  // keys Active/Empty, not the whole FE→400G ramp.
  const { content: legend, report: onLegend } = useLegendCollector()
  // Memoized: this is the faceplate's `interfaces` prop, and a fresh array each
  // render invalidates every memo downstream of it.
  const physical = useMemo(
    () => (q.data?.results ?? []).filter((i) => !i.virtual),
    [q.data]
  )
  // The device says it has ports (or its type a photo): the panel holds its
  // place while they load instead of popping in and pushing the column down.
  if (q.isPending)
    return device.interface_count > 0 || hasTypeImage || model ? (
      <Section title="Panel" boxed>
        <Loading className="min-h-32" />
      </Section>
    ) : null
  // Nothing to draw at all - no ports, no type photo, no model.
  if (physical.length === 0 && !hasTypeImage && !model) return null

  // The views this device actually offers: Photo (image + live port markers),
  // Rendered (mm-true schematic), Bare (the plain rack-face photo). Chosen view
  // is validated against the available set so async data can't strand it.
  const views: { value: PanelView; label: string }[] = [
    ...(usePhoto ? [{ value: "photo" as const, label: "Photo" }] : []),
    ...(physical.length
      ? [{ value: "rendered" as const, label: "Rendered" }]
      : []),
    ...(hasTypeImage ? [{ value: "bare" as const, label: "Bare" }] : []),
    ...(model ? [{ value: "model" as const, label: "3D" }] : []),
  ]
  const effView: PanelView =
    model && (linked || lead === "model")
      ? "model"
      : (views.find((v) => v.value === view && v.value !== "model")?.value ??
        views[0]?.value ??
        "rendered")
  const hasRear =
    effView === "model"
      ? false
      : effView === "rendered"
        ? (savedDoc?.rear?.length ?? 0) > 0
        : !!rearImg
  const showRear = side === "rear"
  const bareSrc = showRear ? rearImg : frontImg

  return (
    <Section
      title="Panel"
      actions={
        <div className="flex items-center gap-2">
          {views.length > 1 && (
            <SegmentedTabs
              value={effView}
              onValueChange={(v) => setView(v as PanelView)}
              items={views}
            />
          )}
          {hasRear && (
            <SegmentedTabs
              value={side}
              onValueChange={setSide}
              items={[
                { value: "front", label: "Front" },
                { value: "rear", label: "Rear" },
              ]}
            />
          )}
          {faceplatePortLabels && effView !== "model" && (
            <span className="flex items-center gap-2 text-xs text-muted-foreground">
              Labels
              <Switch
                checked={portLabelsShown}
                onCheckedChange={setPortLabelsShown}
                aria-label="Port labels"
              />
            </span>
          )}
        </div>
      }
    >
      {effView === "model" && model ? (
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <ModelViewerFrame
            source={{
              model,
              sizeMm: dt,
              deviceId,
              deviceName: device.name,
              serial: device.serial_number,
              manufacturerId: dt?.manufacturer_id,
              stackId: device.virtual_chassis?.id ?? null,
              pose: device.floor_pose,
            }}
            {...view3d}
            note={
              model.generated
                ? "Generated"
                : model.source === "type"
                  ? "From type"
                  : "Own model"
            }
          />
          <FaceplateLegend
            className="border-t border-border px-4 py-2"
            observed={!!observed}
            trunk={false}
          />
        </div>
      ) : (
        <div
          className="fp-glow rounded-lg border border-border bg-card p-4 lg:p-5"
          data-glow={glow ?? undefined}
        >
          {showRear && !hasRear ? (
            <p className="py-6 text-center text-sm text-muted-foreground">
              No rear panel defined for this device type.
            </p>
          ) : effView === "bare" ? (
            bareSrc ? (
              <div className="flex aspect-[6/1] w-full items-center justify-center overflow-hidden rounded-md border border-border bg-muted">
                <img
                  src={bareSrc}
                  alt={`${side} of ${dt?.name ?? "device"}`}
                  className="h-full w-full object-contain"
                />
              </div>
            ) : (
              <p className="py-6 text-center text-sm text-muted-foreground">
                No {side} image for this device type.
              </p>
            )
          ) : (
            <>
              <FaceplateView
                mode={effView === "photo" ? "image" : "rendered"}
                deviceTypeId={dt?.id}
                deviceId={deviceId}
                interfaces={physical}
                vcPosition={device.vc_position}
                side={side}
                fit="container"
                observed={observed}
                onLegend={onLegend}
                portLabels={device.port_labels}
              />
              <FaceplateLegend
                className="mt-2"
                observed={!!observed}
                content={legend}
              />
            </>
          )}
        </div>
      )}
    </Section>
  )
}

interface ListResp<T> {
  count: number
  results: T[]
}

function DeviceInterfacesPane({
  deviceId,
  virtualChassis,
  canAdd,
  canEdit,
  canSync,
  canAddIp,
  canAssignIp,
}: {
  deviceId: string
  virtualChassis: Device["virtual_chassis"]
  canAdd: boolean
  canEdit: boolean
  canSync: boolean
  canAddIp: boolean
  canAssignIp: boolean
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const canConnect = canStartCable(canDo)
  const canChangeCable = canDo("cable", "change")
  const canDeleteCable = canDo("cable", "delete")
  const canReserve = canDo("portreservation", "add")
  const barSlot = useContext(BarSlotContext)
  const [assignTarget, setAssignTarget] = useState<AssignIpTarget | null>(null)
  const [traceTarget, setTraceTarget] = useState<TraceTarget | null>(null)
  // Every device - master included - defaults to its OWN interface table (the
  // normal per-device table with add/edit/sync actions). The combined
  // whole-stack view stays one click away via the toggle.
  const [scope, setScope] = useState<"member" | "stack">("member")
  const vcQuery = useQuery({
    queryKey: ["virtual-chassis", virtualChassis?.id],
    queryFn: () =>
      api<VirtualChassis>(`/api/virtual-chassis/${virtualChassis!.id}/`),
    enabled: !!virtualChassis,
  })
  const stackMembers = useMemo(
    () =>
      [...(vcQuery.data?.members ?? [])].sort((a, b) => {
        const pa = a.vc_position ?? Number.MAX_SAFE_INTEGER
        const pb = b.vc_position ?? Number.MAX_SAFE_INTEGER
        return pa - pb || naturalCompare(a.name, b.name)
      }),
    [vcQuery.data]
  )
  const stackIfaces = useStackInterfaces(
    virtualChassis && scope === "stack" ? stackMembers : []
  )
  const q = useQuery({
    queryKey: ["device-interfaces", deviceId],
    queryFn: () =>
      api<ListResp<Interface>>(`/api/devices/${deviceId}/interfaces/`),
  })

  // "Sync from SNMP": create observed interfaces, fix MAC/admin drift, and
  // assign observed IPs in one shot (the source-of-truth catch-up).
  const sync = useMutation({
    mutationFn: () =>
      api<{
        interfaces_created: number
        interfaces_updated: number
        ips_assigned: number
        ips_skipped: number
        vlans_assigned: number
      }>(`/api/monitoring/devices/${deviceId}/snmp/sync/`, { method: "POST" }),
    onSuccess: (r) => {
      const bits = [
        r.interfaces_created && `${r.interfaces_created} interface(s) added`,
        r.interfaces_updated && `${r.interfaces_updated} updated`,
        r.ips_assigned && `${r.ips_assigned} IP(s) assigned`,
        r.vlans_assigned && `${r.vlans_assigned} VLAN(s) set`,
      ].filter(Boolean)
      toast.success(
        bits.length
          ? `Synced - ${bits.join(", ")}`
          : "Already in sync with SNMP"
      )
      if (r.ips_skipped)
        toast.info(
          `${r.ips_skipped} IP(s) skipped - no containing prefix (add the prefix, then sync again).`
        )
      qc.invalidateQueries({ queryKey: ["device-interfaces", deviceId] })
      qc.invalidateQueries({ queryKey: ["device-ips", deviceId] })
      qc.invalidateQueries({ queryKey: ["device", deviceId] })
      qc.invalidateQueries({ queryKey: ["device-snmp-drift", deviceId] })
      invalidatePortCounts(qc)
    },
    onError: (e) => apiErrorToast(e),
  })
  // The utilization card's drill-down (?cabled=free) seeds the chip filter;
  // the chips stay usable on their own afterwards.
  const { cabled: cabledParam } = Route.useSearch()
  const [cabled, setCabled] = useState<CableState | null>(cabledParam ?? null)
  useEffect(() => setCabled(cabledParam ?? null), [cabledParam])
  const allIfaces = q.data?.results
  const cabledCounts = useMemo(() => {
    const c: Partial<Record<CableState, number>> = {}
    for (const s of CABLE_STATES)
      c[s] = (allIfaces ?? []).filter((i) =>
        cableStateMatches(cableState(i), s)
      ).length
    return c
  }, [allIfaces])
  const rows = useMemo(
    () =>
      nestInterfaces(
        (allIfaces ?? []).filter(
          (i) => !cabled || cableStateMatches(cableState(i), cabled)
        )
      ),
    [allIfaces, cabled]
  )
  const [selIfaces, setSelIfaces] = useState<NestedInterface[]>([])
  // SNMP drift → badge the affected interface rows so drift is easy to spot
  // (review/accept stays manual in the Drift panel - source of truth wins).
  const driftQ = useQuery({
    queryKey: ["device-snmp-drift", deviceId],
    queryFn: () =>
      api<{ drift: SnmpDriftItem[] }>(
        `/api/monitoring/devices/${deviceId}/snmp/drift/`
      ),
  })
  const plannedMap = usePlannedChangeMap()
  const driftByIface = useMemo(() => {
    const m = new Map<string, SnmpDriftItem[]>()
    for (const it of driftQ.data?.drift ?? []) {
      const id = "interface_id" in it ? it.interface_id : null
      if (id) m.set(id, [...(m.get(id) ?? []), it])
    }
    return m
  }, [driftQ.data])
  // MAC tracking (#284): one fetch for the table's Learned MACs column - this
  // device's ports, or the whole stack's observation for the stack table.
  const macsQ = useDeviceMacs(deviceId, "member")
  const learnedMacs = useMemo(
    () => learnedByInterface(macsQ.data, { deviceId, view: "member" }),
    [macsQ.data, deviceId]
  )
  const stackMacsQ = useDeviceMacs(deviceId, "observed", {
    enabled: !!virtualChassis && scope === "stack",
  })
  const stackLearnedMacs = useMemo(
    () => learnedByInterface(stackMacsQ.data, { deviceId, view: "observed" }),
    [stackMacsQ.data, deviceId]
  )
  // Stack ports in a ring derived from member order say so in their cable
  // cell (components/stack-link-row).
  const stackLinks = useDerivedStackLinks(deviceId, !!virtualChassis)
  const derivedStack = useMemo(
    () => new Set(Object.keys(stackLinks.data ?? {})),
    [stackLinks.data]
  )
  const columns = useMemo<ColumnDef<NestedInterface>[]>(() => {
    // Same columns + same row actions as the whole-stack table (shared builders)
    // - the two views must never drift apart.
    const actions = buildInterfaceActionColumns<NestedInterface>({
      deviceIdFor: () => deviceId,
      canAddIp,
      canAssignIp,
      canEdit,
      canChangeCable,
      canDeleteCable,
      canConnect,
      canReserve,
      onTrace: setTraceTarget,
      onAssignIp: setAssignTarget,
    })
    return [
      ...(canEdit ? [selectionColumn<NestedInterface>()] : []),
      ...buildInterfaceColumns({
        include: DEVICE_INTERFACE_COLUMNS,
        driftByIface,
        planned: plannedMap,
        learnedMacs,
        derivedStack,
      }),
      ...actions,
    ]
  }, [
    deviceId,
    derivedStack,
    canAddIp,
    canAssignIp,
    canEdit,
    canChangeCable,
    canConnect,
    canReserve,
    driftByIface,
    learnedMacs,
  ])
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      {barSlot &&
        (canAdd || canSync || virtualChassis) &&
        createPortal(
          <>
            {virtualChassis && (
              // The canonical segmented control (never hand-rolled), so this
              // scope switch looks identical to every other tab strip.
              <SegmentedTabs
                className="mr-auto"
                value={scope}
                onValueChange={setScope}
                items={[
                  {
                    value: "member",
                    label: "This member",
                    count: q.data?.results.length,
                  },
                  {
                    value: "stack",
                    label: `Whole stack (${virtualChassis.name})`,
                    count: stackIfaces.count,
                  },
                ]}
              />
            )}
            {canSync && (
              <Button
                writes="POST /api/monitoring/devices/{}/snmp/sync/"
                size="sm"
                variant="outline"
                disabled={sync.isPending}
                onClick={() => sync.mutate()}
                title="Create observed interfaces, fix MAC/status, and assign discovered IPs"
              >
                <RefreshCw
                  className={
                    "h-3.5 w-3.5 " + (sync.isPending ? "animate-spin" : "")
                  }
                />
                Sync from SNMP
              </Button>
            )}
            {canSync && learnedMacs && (
              <RefreshMacsButton deviceId={deviceId} />
            )}
            {canConnect && (
              <Button size="sm" variant="outline" asChild>
                <Link to="/cables/new">
                  <CableIcon className="h-3.5 w-3.5" /> Connect cable
                </Link>
              </Button>
            )}
            {canAdd && (
              <>
                <Button size="sm" variant="outline" asChild>
                  <Link to="/interfaces/bulk" search={{ device: deviceId }}>
                    Bulk add
                  </Link>
                </Button>
                <Button size="sm" asChild>
                  <Link to="/interfaces/new" search={{ device: deviceId }}>
                    Add interface
                  </Link>
                </Button>
              </>
            )}
          </>,
          barSlot
        )}
      {(!virtualChassis || scope === "member") && (
        <CabledFilterChips
          value={cabled}
          onChange={setCabled}
          counts={cabledCounts}
        />
      )}
      {virtualChassis && scope === "stack" ? (
        <StackInterfacesTable
          rows={stackIfaces.rows}
          loading={stackIfaces.loading || vcQuery.isLoading}
          error={stackIfaces.error ?? (vcQuery.error as Error | null)}
          highlightMemberId={deviceId}
          learnedMacs={stackLearnedMacs}
          // Same row actions as "This member" - the dialogs below serve both
          // (Assign IP carries the row's own member id).
          actions={{
            canAddIp,
            canAssignIp,
            canEdit,
            canChangeCable,
            canDeleteCable,
            canConnect,
            canReserve,
            onTrace: setTraceTarget,
            onAssignIp: setAssignTarget,
          }}
        />
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {cabled
            ? "No interfaces match this filter."
            : "No interfaces on this device yet."}
        </p>
      ) : (
        <DataTable
          data={rows}
          total={q.data?.count}
          columns={columns}
          rowStyle={(r) => portTint(r)}
          tableId="device-interfaces"
          stickyHeader
          searchable
          searchPlaceholder="Search interfaces…"
          onSelectedRowsChange={setSelIfaces}
        />
      )}
      <ComponentBulkBar
        endpoint="/api/interfaces/"
        kindLabel="interface"
        selected={selIfaces}
        reset
        onCleared={() => setSelIfaces([])}
        // The Uplink choice reclassifies ports, so the MAC tables reread.
        invalidate={[
          ["device-interfaces", deviceId],
          ["device-macs"],
          // An interface page and its MACs tab show the Uplink setting (#306).
          ["interface"],
          ["interface-macs"],
          ["mac"],
        ]}
        fields={[
          { key: "enabled", label: "Enabled", kind: "bool" },
          { key: "mark_connected", label: "Mark connected", kind: "bool" },
          {
            key: "status_id",
            label: "Status",
            kind: "status",
            statusModel: "interface",
          },
          {
            key: "type",
            label: "Type",
            kind: "choice",
            choices: "interface_types",
          },
          {
            key: "mode",
            label: "802.1Q mode",
            kind: "choice",
            choices: "interface_modes",
          },
          { key: "vlan_id", label: "Untagged VLAN", kind: "vlan" },
          { key: "vrf_id", label: "VRF", kind: "vrf" },
          { key: "mtu", label: "MTU", kind: "int" },
          { key: "speed", label: "Speed", kind: "text", hint: "e.g. 10G" },
          {
            key: "duplex",
            label: "Duplex",
            kind: "choice",
            choices: "interface_duplex",
          },
          { key: "mgmt_only", label: "Management only", kind: "bool" },
          { key: "stack_port", label: "Stack port", kind: "bool" },
          {
            // One choice, two fields (#284) - see uplinkFields.
            key: "uplink",
            label: "Uplink",
            kind: "options",
            options: UPLINK_OPTIONS,
            expand: (v) => uplinkFields(v as UplinkMode),
          },
          { key: "macsec_enabled", label: "MACsec", kind: "bool" },
          {
            key: "macsec_cipher",
            label: "MACsec cipher",
            kind: "options",
            options: MACSEC_CIPHER_OPTIONS,
          },
          {
            key: "macsec_keychain_id",
            label: "MACsec keychain",
            kind: "object",
            object_model: "routingkeychain",
            endpoint: "/api/routing/keychains/",
          },
          {
            key: "macsec_replay_window",
            label: "MACsec replay window",
            kind: "int",
          },
          { key: "description", label: "Description", kind: "text" },
        ]}
        tags
        canDelete={canEdit}
      />
      <AssignIpDialog
        target={assignTarget}
        onOpenChange={(o) => !o && setAssignTarget(null)}
      />
      <InterfaceTraceDialog
        target={traceTarget}
        onOpenChange={(o) => !o && setTraceTarget(null)}
      />
    </div>
  )
}

/** Per-device photo-port override editor (special devices): same editor as
 * the type's Photo ports tab, but the palette lists THIS device's real
 * components and Save writes Device.image_ports. Null = inherit the type. */
function DevicePhotoPortsTab({ device: d }: { device: Device }) {
  const dt = useQuery({
    queryKey: ["device-type", d.device_type?.id],
    queryFn: () => api<DeviceType>(`/api/device-types/${d.device_type!.id}/`),
    enabled: !!d.device_type?.id,
    staleTime: 5 * 60_000,
  })
  if (!d.device_type?.id)
    return (
      <p className="text-sm text-muted-foreground">
        No device type - photo ports live on the type's images.
      </p>
    )
  if (!dt.data) return <Loading />
  return (
    <div className="grid gap-3">
      <p className="text-[11px] text-muted-foreground">
        {d.image_ports != null
          ? "This device overrides the type's layout - edits apply to this device only."
          : "Editing here creates a device-only override; the type's shared layout stays untouched."}
      </p>
      <DeviceTypeImagePortsPane
        deviceType={dt.data}
        device={{ id: d.id, name: d.name, image_ports: d.image_ports ?? null }}
      />
    </div>
  )
}
