import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"
import { UtilCell } from "@/components/cells/util-cell"

import type {
  BulkStatusEntry,
  ComplianceViolation,
  Device,
  PrtgDeviceState,
} from "@/lib/api"
import { deviceTypeLabel } from "@/lib/device-type-label"
import { SortHeader, selectionColumn } from "@/components/data-table"
import {
  monitoringBucket,
  monitoringFacet,
} from "@/components/columns/monitoring-facet"
import { StatusBadge } from "@/components/status-badge"
import { MixedStatusBadge } from "@/components/monitoring/mixed-status-badge"
import { availabilityColumn, slaColumn } from "@/components/columns/sla-column"
import type { SlaColumnOpts } from "@/components/columns/sla-column"
import { ExternalChips } from "@/components/monitoring/external-chips"
import { ExternalStatusHover } from "@/components/monitoring/external-status"
import { prtgColumn } from "@/components/columns/prtg-columns"
import { ViolationBadge } from "@/components/compliance/violation-badge"
import {
  DeviceDriftMarker,
  type DeviceDriftRow,
} from "@/components/monitoring/device-drift-badge"
import { ProblemMarker } from "@/components/problems/badges"
import { problemColumn } from "@/components/columns/problem-column"
import {
  PlannedChangeMarker,
  type PlannedTargetRow,
} from "@/components/planning/planned-change-badge"
import { dash } from "@/components/cells/dash"
import { OnTheWayMarker } from "@/components/delivery-bits"
import { numidColumn } from "@/components/cells/numid"
import { ColorBadge } from "@/components/cells/color-badge"
import { NamedIcon } from "@/components/dynamic-icon"
import {
  LifecycleFlag,
  lifecycleNextColumn,
} from "@/components/cells/lifecycle-cell"
import { PlatformCell } from "@/components/cells/platform-cell"
import {
  softwareTargetColumn,
  softwareVersionColumn,
} from "@/components/cells/software-version-cell"
import { eolColumn } from "@/components/cells/eol-cell"
import { expectedOnColumn } from "@/components/cells/expected-on"
import {
  vulnHostColumn,
  vulnKevColumn,
  vulnScoreColumn,
} from "@/components/columns/vulnerability-columns"
import { osUpdatedColumn } from "@/components/columns/update-columns"
import { coverageColumn } from "@/components/cells/coverage-cell"
import { cabinetColumn } from "@/components/cells/cabinet-cell"
import { coolingMethodColumn } from "@/components/cells/cooling-cell"
import { rackColumn } from "@/components/cells/rack-cell"
import { siteColumn } from "@/components/cells/site-cell"
import { tagsColumn } from "@/components/cells/tag-list"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import { deviceProfilesColumn } from "@/components/columns/device-profile-columns"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"

// The one source of truth for "a table of devices". Every surface that lists
// devices - /devices, the embedded table on a related object's detail page, the
// rack devices pane, the monitoring configuration tab, the compliance
// affected-objects table - builds its columns here so a device row reads
// identically everywhere. Page-specific columns (rack position, monitoring
// bindings) are spliced around this factory's output; the shared cells are
// never re-authored inline.
//
// Facet meta (useTableFilters) is attached where it makes sense; pages that
// don't render a facet rail simply ignore it.

export type DeviceColumnId =
  | "numid"
  | "name"
  | "status"
  | "problem"
  | "role"
  | "platform"
  | "eol"
  | "coverage"
  | "lifecycle_next"
  | "type"
  | "manufacturer"
  | "cooling"
  | "site"
  | "rack"
  | "cabinet"
  | "station"
  | "station_slot"
  | "serial"
  | "software_version"
  | "software_target"
  | "expected_on"
  | "os_updated"
  | "vulnerabilities"
  | "vuln_kev"
  | "vuln_score"
  | "ips"
  | "ports"
  | "monitoring"
  | "prtg"
  | "sla"
  | "availability"
  | "primary_ip"
  | "secondary_ip"
  | "oob_ip"
  | "description"
  | "profiles"
  | "tags"
  | "updated"

const CANONICAL_ORDER: DeviceColumnId[] = [
  "numid",
  "name",
  "status",
  "problem",
  "role",
  "platform",
  "eol",
  "coverage",
  "lifecycle_next",
  "type",
  "manufacturer",
  "cooling",
  "site",
  "rack",
  "cabinet",
  "station",
  "station_slot",
  "serial",
  "software_version",
  "software_target",
  "expected_on",
  "os_updated",
  "vulnerabilities",
  "vuln_kev",
  "vuln_score",
  "ips",
  "ports",
  "monitoring",
  "prtg",
  "sla",
  "availability",
  "primary_ip",
  "secondary_ip",
  "oob_ip",
  "description",
  "profiles",
  "tags",
  "updated",
]

export interface DeviceColumnOpts<T extends Device = Device> {
  /** Drop columns (e.g. the Site page omits "site"). */
  omit?: DeviceColumnId[]
  /** Keep only these columns (canonical order still applies). */
  include?: DeviceColumnId[]
  /** Leading checkbox column for bulk selection. */
  selection?: boolean
  /** Leading "#" numid column - gate on `useMe().humanIds`. */
  humanIds?: boolean
  /** Compliance violation badge next to the name. Pass a pre-resolved map to
   * avoid one lookup per row; `true` lets each badge subscribe itself (the
   * shared query is cached, so a table of rows still costs one fetch). */
  violations?: boolean | Map<string, ComplianceViolation[]>
  /** Fleet drift map from `useDriftMap()` - one request per table, shared by
   * every row. Omit on views that are already about drift. */
  drift?: Map<string, DeviceDriftRow>
  /** Open planned changes keyed by "api.device:<id>", from
   * `usePlannedChangeMap()` - one request per table. */
  planned?: Map<string, PlannedTargetRow>
  /** Monitoring status per device id - enables the "Monitoring" column. */
  monitoring?: Record<string, BulkStatusEntry>
  /** PRTG roll-up per device id, from `usePrtgDeviceStates()` - enables the
   * "PRTG" column (hidden until ticked). */
  prtg?: Record<string, PrtgDeviceState>
  /** From `useSlaStatus` - enables the "SLA" and "Availability" columns. */
  sla?: SlaColumnOpts
  /** Port utilization % per device id (null = has ports table entry but no
   * ports) - enables the "Ports" bar column. One roll-up request per table. */
  portUtil?: Map<string, number>
  /** End-of-life column from the platform's mapping (#8) - pass
   * `useEolSettings().enabled`; the column only exists while it is on. */
  eol?: boolean
  /** Vulnerabilities and its KEV facet column (#451) - pass
   * `useVulnSettings().enabled`; the server fills them on table rows. */
  vulns?: boolean
  /** Discovery is on: the OS last updated column, hidden until ticked. */
  updates?: boolean
  /** Wire tag chips to a page-level tag filter (defaults to inert). */
  tagFilter?: { activeSlugs: Set<string>; onToggle: (slug: string) => void }
  /** Trailing RowActions column. */
  actions?: ActionsColumnOpts<T>
}

/** A device IP designation (primary / secondary / management), linked to its
 * IP. Neutral link - in-cell links underline on hover, they are not blue. */
export function DeviceIpRef({
  ip,
}: {
  ip?: { id: string; ip_address: string; dns_name?: string } | null
}) {
  if (!ip) return dash
  return (
    <Link
      to="/ips/$id"
      params={{ id: ip.id }}
      className="link font-mono text-xs"
      title={ip.dns_name || undefined}
    >
      {ip.ip_address}
    </Link>
  )
}

export function buildDeviceColumns<T extends Device = Device>(
  opts: DeviceColumnOpts<T> = {}
): ColumnDef<T, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  // The "#" column only exists where the deployment enables human ids, and the
  // Monitoring column only where the page fetched bulk status.
  if (!opts.humanIds) omit.add("numid")
  if (!opts.monitoring) omit.add("monitoring")
  if (!opts.prtg) omit.add("prtg")
  if (!opts.sla) {
    omit.add("sla")
    omit.add("availability")
  }
  if (!opts.portUtil) omit.add("ports")
  if (!opts.eol) omit.add("eol")
  if (!opts.updates) omit.add("os_updated")
  if (!opts.vulns) {
    omit.add("vulnerabilities")
    omit.add("vuln_kev")
    omit.add("vuln_score")
  }
  const keep = (id: DeviceColumnId) =>
    !omit.has(id) && (!opts.include || opts.include.includes(id))

  // Where a device sits - a rack or a cabinet, never both - side by side,
  // offered hidden in the Columns menu as the catalog's Rack column was. No
  // facets: the rail keeps to what a fleet is narrowed by.
  const placement = (
    col: ColumnDef<T, unknown>,
    label: string
  ): ColumnDef<T, unknown> => ({
    ...col,
    meta: { label, defaultHidden: true },
  })

  const ipDesignation = (
    id: "primary_ip" | "secondary_ip" | "oob_ip",
    header: string,
    get: (row: T) => Device["secondary_ip"]
  ): ColumnDef<T, unknown> => ({
    id,
    accessorFn: (r) => get(r)?.ip_address ?? "",
    header,
    cell: ({ row }) => <DeviceIpRef ip={get(row.original)} />,
  })

  const byId: Record<DeviceColumnId, () => ColumnDef<T, unknown>> = {
    problem: () => problemColumn<T>("device"),
    numid: () => numidColumn<T>({ get: (r) => r.numid }),
    name: () => ({
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5">
          <Link
            to="/devices/$id"
            params={{ id: row.original.id }}
            className="link font-mono font-medium"
          >
            {row.original.name}
          </Link>
          {opts.violations && (
            <ViolationBadge
              objectId={row.original.id}
              objectType="device"
              map={opts.violations === true ? undefined : opts.violations}
            />
          )}
          {/* Drift beside compliance: a compliance rule failing and the device
              reporting something else are different problems, and the list was
              only ever showing the first. Distinct glyph, distinct tooltip. */}
          {opts.drift && (
            <DeviceDriftMarker deviceId={row.original.id} map={opts.drift} />
          )}
          {opts.planned && (
            <PlannedChangeMarker
              objectType="api.device"
              objectId={row.original.id}
              map={opts.planned}
            />
          )}
          <OnTheWayMarker deviceId={row.original.id} />
          <ProblemMarker kind="device" id={row.original.id} />
        </span>
      ),
    }),
    status: () => ({
      id: "status",
      accessorFn: (r) => r.status?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Status" />,
      cell: ({ row }) => <StatusBadge status={row.original.status} />,
      meta: {
        facet: {
          kind: "enum",
          label: "Status",
          get: (r: T) => r.status?.id ?? "__none__",
          formatValue: (_v, sample) => ({
            label: sample.status?.name ?? "No status",
            color: sample.status?.color,
            textColor: sample.status?.text_color,
          }),
        },
        export: { value: (r) => r.status?.name ?? "" },
      },
    }),
    role: () => ({
      id: "role",
      accessorFn: (r) => r.role?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Role" />,
      cell: ({ row }) =>
        row.original.role ? (
          <Link
            to="/device-roles/$id"
            params={{ id: row.original.role.id }}
            className="link"
          >
            <ColorBadge
              name={row.original.role.name}
              color={row.original.role.color || undefined}
              icon={<NamedIcon name={row.original.role.icon} />}
            />
          </Link>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Role",
          get: (r: T) => r.role?.id ?? "__none__",
          formatValue: (_v, sample) => ({
            label: sample.role?.name ?? "No role",
            color: sample.role?.color,
          }),
        },
      },
    }),
    platform: () => ({
      id: "platform",
      accessorFn: (r) => r.platform?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Platform" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5">
          <PlatformCell platform={row.original.platform} />
          <LifecycleFlag state={row.original.platform?.lifecycle_state} />
        </span>
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "Platform",
          get: (r: T) => r.platform?.id ?? "__none__",
          formatValue: (_v, sample) => ({
            label: sample.platform?.name ?? "No platform",
          }),
        },
      },
    }),
    eol: () => eolColumn<T>({ get: (r) => r.platform?.eol }),
    // Open vulnerability records (#451), annotated on the table row.
    os_updated: () =>
      osUpdatedColumn<T>({ get: (r) => r.os_updated_on, hidden: true }),
    vulnerabilities: () => vulnHostColumn<T>((r) => r.vulnerabilities),
    vuln_kev: () => vulnKevColumn<T>((r) => r.vulnerabilities),
    // The top open score, coloured by its severity (#451).
    vuln_score: () =>
      vulnScoreColumn<T>("device", (r) => r.vulnerability_summary),
    // Support & warranty coverage (#421), derived server-side per row.
    coverage: () => coverageColumn<T>({ get: (r) => r.coverage }),
    // The soonest of hardware, OS and coverage (#436); hidden by default.
    lifecycle_next: () =>
      lifecycleNextColumn<T>({ get: (r) => r.lifecycle_next }),
    type: () => ({
      id: "type",
      accessorFn: (r) => r.device_type?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) =>
        row.original.device_type ? (
          <span className="inline-flex items-center gap-1.5">
            <Link
              to="/device-types/$id"
              params={{ id: row.original.device_type.id }}
              className="link"
            >
              {deviceTypeLabel(row.original.device_type)}
            </Link>
            <LifecycleFlag state={row.original.device_type.lifecycle_state} />
          </span>
        ) : (
          dash
        ),
      meta: {
        field: "device_type",
        facet: {
          kind: "enum",
          label: "Type",
          get: (r: T) => r.device_type?.id ?? "__none__",
          formatValue: (_v, sample) => ({
            label: sample.device_type?.name ?? "No type",
          }),
        },
      },
    }),
    manufacturer: () => ({
      id: "manufacturer",
      accessorFn: (r) => r.device_type?.manufacturer ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="Manufacturer" />
      ),
      cell: ({ row }) => {
        const dt = row.original.device_type
        if (!dt?.manufacturer) return dash
        return dt.manufacturer_id ? (
          <Link
            to="/manufacturers/$id"
            params={{ id: dt.manufacturer_id }}
            className="link"
          >
            {dt.manufacturer}
          </Link>
        ) : (
          dt.manufacturer
        )
      },
      meta: {
        field: "device_type.manufacturer",
        facet: {
          kind: "enum",
          label: "Manufacturer",
          // Rows carry the manufacturer NAME (not id), so the facet buckets by
          // name - matching the dashboard "Devices by manufacturer" deep-link.
          get: (r: T) => r.device_type?.manufacturer ?? "__none__",
          formatValue: (v) => ({ label: v }),
        },
      },
    }),
    // The effective method (#434): its own, else its type's, else air.
    cooling: () =>
      coolingMethodColumn<T>({
        get: (r) => r.effective_cooling_method,
        field: ["cooling_method", "effective_cooling_method"],
      }),
    site: () => siteColumn<T>({ get: (r) => r.site }),
    rack: () => placement(rackColumn<T>({ get: (r) => r.rack }), "Rack"),
    cabinet: () =>
      placement(cabinetColumn<T>({ get: (r) => r.cabinet }), "Cabinet"),
    // Its PLC station and slot (#570), offered hidden like the placement.
    station: () => ({
      id: "station",
      accessorFn: (r) => r.station?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Station" />,
      cell: ({ row }) =>
        row.original.station ? (
          <Link
            to="/stations/$id"
            params={{ id: row.original.station.id }}
            className="link"
          >
            {row.original.station.name}
          </Link>
        ) : (
          dash
        ),
      meta: {
        label: "Station",
        defaultHidden: true,
        facet: {
          kind: "enum",
          label: "Station",
          get: (r: T) => r.station?.id ?? "__none__",
          formatValue: (_v, sample) => ({
            label: sample.station?.name ?? "No station",
          }),
        },
        export: { value: (r) => r.station?.name ?? "" },
      },
    }),
    station_slot: () => ({
      id: "station_slot",
      accessorFn: (r) => r.station_slot ?? null,
      header: ({ column }) => <SortHeader column={column} label="Slot" />,
      cell: ({ row }) =>
        row.original.station_slot != null ? (
          <span className="num">{row.original.station_slot}</span>
        ) : (
          dash
        ),
      meta: { label: "Slot", defaultHidden: true },
    }),
    serial: () => ({
      id: "serial",
      accessorKey: "serial_number",
      header: ({ column }) => <SortHeader column={column} label="Serial" />,
      cell: ({ row }) =>
        row.original.serial_number ? (
          <span className="font-mono text-xs">
            {row.original.serial_number}
          </span>
        ) : (
          dash
        ),
    }),
    software_version: () =>
      softwareVersionColumn<T>({ get: (r) => r.software_version }),
    software_target: () =>
      softwareTargetColumn<T>({
        target: (r) => (r.platform ?? r.effective_platform)?.target_version,
        version: (r) => r.software_version,
      }),
    expected_on: () => expectedOnColumn<T>(),
    ports: () => ({
      id: "ports",
      accessorFn: (d) => opts.portUtil?.get(d.id) ?? -1,
      header: ({ column }) => <SortHeader column={column} label="Ports" />,
      cell: ({ row }) => (
        <UtilCell pct={opts.portUtil?.get(row.original.id) ?? null} />
      ),
      meta: {
        facet: {
          kind: "range",
          label: "Ports used",
          unit: "%",
          get: (r: T) => opts.portUtil?.get(r.id) ?? null,
          min: 0,
          max: 100,
        },
      },
    }),
    ips: () => ({
      id: "ips",
      accessorKey: "ip_count",
      header: ({ column }) => <SortHeader column={column} label="IPs" />,
      cell: ({ row }) => (
        <Link
          to="/devices/$id"
          params={{ id: row.original.id }}
          search={{ tab: "ips" }}
          className="num link text-xs"
        >
          {row.original.ip_count}
        </Link>
      ),
      meta: {
        facet: {
          kind: "range",
          label: "IPs",
          get: (r: T) => r.ip_count,
          min: 0,
        },
      },
    }),
    monitoring: () => ({
      id: "monitoring",
      accessorFn: (r) => monitoringBucket(opts.monitoring?.[r.id]),
      header: ({ column }) => <SortHeader column={column} label="Monitoring" />,
      cell: ({ row }) => {
        const e = opts.monitoring?.[row.original.id]
        if (!e || !e.status) return dash
        return (
          <ExternalStatusHover entry={e}>
            <MixedStatusBadge counts={e.counts} status={e.status} />
            <ExternalChips entry={e} />
          </ExternalStatusHover>
        )
      },
      // The rollup is a facet like any status: the rail lists the observed
      // states and the badge in the row toggles its bucket. A split badge
      // (checks in more than one state) is its own "Mixed" bucket rather than
      // hiding under its worst state, and rows with no rollup read as "Not
      // monitored" like the "No status" bucket next door.
      meta: {
        facet: monitoringFacet<T>((r) => opts.monitoring?.[r.id]),
      },
    }),
    prtg: () => prtgColumn<T>(opts.prtg!),
    sla: () => slaColumn<T>(opts.sla!, (r) => r.id),
    availability: () => availabilityColumn<T>(opts.sla!, (r) => r.id),
    primary_ip: () =>
      ipDesignation("primary_ip", "Primary IP", (r) => r.primary_ip),
    secondary_ip: () =>
      ipDesignation("secondary_ip", "Secondary IP", (r) => r.secondary_ip),
    oob_ip: () => ipDesignation("oob_ip", "Management IP", (r) => r.oob_ip),
    description: () => ({
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) => (
        <span className="line-clamp-1 block text-muted-foreground">
          {row.original.description || "-"}
        </span>
      ),
    }),
    profiles: () => deviceProfilesColumn<T>(),
    tags: () =>
      tagsColumn<T>({
        getTags: (r) => r.tags,
        activeSlugs: opts.tagFilter?.activeSlugs,
        onToggle: opts.tagFilter?.onToggle,
      }),
    updated: () =>
      timeAgoColumn<T>({
        id: "updated",
        header: "Updated",
        get: (r) => r.updated_at,
        align: "right",
      }),
  }

  const cols: ColumnDef<T, unknown>[] = []
  if (opts.selection) cols.push(selectionColumn<T>())
  for (const id of CANONICAL_ORDER) if (keep(id)) cols.push(byId[id]())
  if (opts.actions) cols.push(actionsColumn<T>(opts.actions))
  return cols
}
