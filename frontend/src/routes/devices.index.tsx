import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import {
  api,
  type BulkStatusEntry,
  type BulkStatusResponse,
  type Device,
} from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { useDriftMap } from "@/components/monitoring/device-drift-badge"
import { usePrtgDeviceStates } from "@/components/columns/prtg-columns"
import { usePlannedChangeMap } from "@/components/planning/planned-change-badge"
import { buildDeviceColumns } from "@/components/columns/device-columns"
import { useEolSettings } from "@/components/cells/eol-cell"
import { useDiscoveryStatus } from "@/components/discovery/status"
import { useVulnSettings } from "@/components/vulnerabilities/use-vuln-settings"
import { wireFacetColumns } from "@/components/table-filters"
import {
  AvailabilityFramePicker,
  useSlaStatus,
} from "@/components/monitoring/sla-status"
import { ListPageShell } from "@/components/list-page-shell"
import { DeviceDeleteDialog } from "@/components/device-delete-dialog"
import { DeviceBulkBar } from "@/components/device-bulk-bar"
import { useCanSetLogin } from "@/components/logins/set-login"
import { useCanApplyProfiles } from "@/components/device-profile-bulk"
import { useMe, objCan } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"
import { useSbomExport, useSbomVexExport } from "@/components/sbom-export"
import { reportExport, useObjectReport } from "@/components/object-report"

/** Ids per port-utilization request: 100 UUIDs keep the URL under the
 * request-line limit. Must match `PORT_UTIL_MAX_IDS` in api/viewsets.py. */
const PORT_UTIL_MAX_IDS = 100

export const Route = createFileRoute("/devices/")({
  // Typed deep-link params, e.g. the "Devices by status / type / site /
  // manufacturer" dashboard cards. They are the live facet params (the rail
  // reads every filter from the URL), declared here so links type-check. Keys
  // are optional so a plain `Link to="/devices"` never has to pass search.
  validateSearch: (
    search: Record<string, unknown>
  ): {
    type?: string
    status?: string
    site?: string
    manufacturer?: string
    coverage?: string
    platform?: string
    role?: string
    software_version?: string
    expected_on?: string
  } => {
    const out: {
      type?: string
      status?: string
      site?: string
      manufacturer?: string
      coverage?: string
      platform?: string
      role?: string
      software_version?: string
      expected_on?: string
    } = {}
    if (typeof search.type === "string") out.type = search.type
    if (typeof search.status === "string") out.status = search.status
    if (typeof search.site === "string") out.site = search.site
    if (typeof search.manufacturer === "string")
      out.manufacturer = search.manufacturer
    // Support coverage status (#421), from the Support coverage widget.
    if (typeof search.coverage === "string") out.coverage = search.coverage
    // Lifecycle → Versions (#451): a platform and version's devices.
    if (typeof search.platform === "string") out.platform = search.platform
    if (typeof search.role === "string") out.role = search.role
    if (typeof search.software_version === "string")
      out.software_version = search.software_version
    // Sites → Overview: what is on its way, late, or installed.
    if (typeof search.expected_on === "string")
      out.expected_on = search.expected_on
    return out
  },
  component: DevicesPage,
})

// Stable empty fallback so `columns` (which depends on `monitoring`) doesn't get
// a fresh object identity every render while the status query is loading - that
// would rebuild the columns each render and retrigger DataTable's selection
// effect in a loop (devices pass onSelectedRowsChange for bulk deploy).
const EMPTY_MON: Record<string, BulkStatusEntry> = {}

// The Ports column for the rail: its range needs no figures.
const NO_PORTS = new Map<string, number>()

/** The rail's facets, counted and filtered by the server over every device
 * (api/list_specs.py). Monitoring, SLA and PRTG come from other requests for
 * the page's rows, so they stay out of the rail and their headers don't
 * sort. */
const DEVICE_FACETS = [
  "problem",
  "status",
  "role",
  "platform",
  "eol",
  "coverage",
  "type",
  "manufacturer",
  "cooling",
  "site",
  "software_version",
  "software_target",
  "expected_on",
  "os_updated",
  "vulnerabilities",
  "vuln_kev",
  "ips",
  "ports",
  "tags",
]

function DevicesPage() {
  const [q, setQ] = useUrlSearch()
  const [deleting, setDeleting] = useState<Device | null>(null)
  const [selected, setSelected] = useState<Device[]>([])

  const { canDo, humanIds } = useMe()
  const canAdd = canDo("device", "add")
  const canEdit = canDo("device", "change")
  const canDelete = canDo("device", "delete")
  // Bulk deploy hands devices to an automation target - gate on being able to
  // see targets (the backend re-checks on the target itself).
  const canDeploy = canDo("automationtarget", "view")
  const canProfiles = useCanApplyProfiles()
  const canSetLogin = useCanSetLogin("device")
  const canSend = canDo("delivery", "add")
  const { enabled: eolOn } = useEolSettings()
  const { enabled: vulnsOn } = useVulnSettings()
  const updatesOn = !!useDiscoveryStatus().data?.active

  // The rail's facets, from the factory's own columns (no row data needed).
  const facetColumns = useMemo(
    () =>
      buildDeviceColumns<Device>({
        eol: eolOn,
        vulns: vulnsOn,
        updates: updatesOn,
        portUtil: NO_PORTS,
      }),
    [eolOn, vulnsOn, updatesOn]
  )
  // One page at a time from the server (#482).
  const list = useServerList<Device>({
    endpoint: "/api/devices/",
    queryKey: "devices",
    columns: facetColumns,
    facets: DEVICE_FACETS,
    savedViews: "device",
  })
  const { query, rows } = list

  // Monitoring roll-up status for the page's devices (separate query so the
  // api app stays decoupled from the monitoring app). Each device rolls up
  // across its assigned IPs' checks. Merged into the table as a status column.
  const deviceIds = useMemo(() => rows.map((r) => r.id), [rows])
  const monQuery = useQuery({
    queryKey: ["device-mon-status", deviceIds],
    // POST - a page of UUIDs makes a URL longer than proxy request-line
    // limits (gunicorn 400s at ~110 ids), which blanked the whole column.
    queryFn: () =>
      api<BulkStatusResponse>("/api/monitoring/status/", {
        method: "POST",
        body: JSON.stringify({ devices: deviceIds }),
      }),
    enabled: deviceIds.length > 0,
  })
  const monitoring = monQuery.data?.statuses ?? EMPTY_MON
  const sla = useSlaStatus("device", deviceIds)
  const prtg = usePrtgDeviceStates()

  const handleDelete = useCallback((d: Device) => setDeleting(d), [])
  const plannedMap = usePlannedChangeMap()
  // The "Ports" bars for the rows on screen only (#488): the whole roll-up
  // was ~1.5 MB on a big tenant. A page past the id limit (a long or grouped
  // page) asks for the lot, as before.
  const [pageIds, setPageIds] = useState<string[]>([])
  const onPageRowsChange = useCallback(
    (rows: Device[]) => setPageIds(rows.map((r) => r.id).sort()),
    []
  )
  const driftMap = useDriftMap(pageIds)
  const portUtilQuery = useQuery({
    queryKey: ["port-utilization-rollup", pageIds],
    queryFn: () =>
      api<{ results: { id: string; pct: number }[] }>(
        pageIds.length <= PORT_UTIL_MAX_IDS
          ? `/api/devices/port-utilization/?ids=${pageIds.join(",")}`
          : "/api/devices/port-utilization/"
      ),
    enabled: pageIds.length > 0,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  })
  const portUtil = useMemo(
    () =>
      new Map(
        (portUtilQuery.data?.results ?? []).map((r) => [r.id, r.pct] as const)
      ),
    [portUtilQuery.data]
  )
  const { selectedValues, toggleValue } = list
  // Built without the rail's selection, so a facet ticked leaves the rows be.
  const built = useMemo<ColumnDef<Device>[]>(
    () =>
      buildDeviceColumns<Device>({
        selection: true,
        humanIds,
        eol: eolOn,
        vulns: vulnsOn,
        updates: updatesOn,
        violations: true,
        drift: driftMap,
        planned: plannedMap,
        monitoring,
        prtg,
        sla: { entries: sla.entries, frame: sla.frame },
        portUtil,
        actions: {
          editTo: "/devices/$id/edit",
          editParams: (d) => ({ id: d.id }),
          canEdit: (d) => objCan(d, "change", canEdit),
          onDelete: handleDelete,
          canDelete: (d) => objCan(d, "delete", canDelete),
        },
      }),
    [
      handleDelete,
      canEdit,
      canDelete,
      monitoring,
      prtg,
      humanIds,
      eolOn,
      vulnsOn,
      updatesOn,
      portUtil,
      sla.entries,
      sla.frame,
      driftMap,
      plannedMap,
    ]
  )
  const columns = useMemo(
    () => wireFacetColumns(built, selectedValues, toggleValue),
    [built, selectedValues, toggleValue]
  )
  const { rail, allIds, search, total } = list
  // The SBOM covers every device the list's filters match, on any page.
  const sbomFilter = useCallback(
    async () => ({ device: await allIds() }),
    [allIds]
  )
  const sbom = useSbomExport(sbomFilter, total === 0)
  const sbomVex = useSbomVexExport(sbomFilter, total === 0)
  // The PDF report of the devices the list's filters match.
  const report = useObjectReport("device")
  const reportItem = reportExport(
    report.openReport,
    async () => ({
      ids: await allIds(),
      filters: search ? { search } : undefined,
      scope: "filtered",
    }),
    total === 0
  )

  return (
    <ListPageShell
      title="Devices"
      count={query.data ? total : undefined}
      rail={rail}
      savedViews={list.savedViews}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, serial…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/devices/new">Add device</Link>
          </Button>
        )
      }
      actions={
        <>
          <AvailabilityFramePicker value={sla.frame} onChange={sla.setFrame} />
          <TableActions
            ioType="device"
            extraExports={
              sbomVex ? [sbom, sbomVex, reportItem] : [sbom, reportItem]
            }
          />
        </>
      }
      query={query}
    >
      <DataTable
        data={rows}
        columns={columns}
        {...list.tableProps}
        flexColumn="description"
        tableId="devices"
        initialColumnVisibility={{
          primary_ip: false,
          secondary_ip: false,
          oob_ip: false,
        }}
        onSelectedRowsChange={
          canDeploy || canDelete || canProfiles || canSend
            ? setSelected
            : undefined
        }
        selectedRows={selected}
        onPageRowsChange={onPageRowsChange}
      />
      {report.dialog}
      <DeviceDeleteDialog
        device={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
      {(canDeploy || canDelete || canProfiles || canSend || canSetLogin) && (
        <DeviceBulkBar
          selected={selected}
          onCleared={() => setSelected([])}
          canDeploy={canDeploy}
          canDelete={canDelete}
          profiles={canProfiles}
          canSend={canSend}
        />
      )}
    </ListPageShell>
  )
}
