import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type {
  BulkStatusEntry,
  PrtgDeviceState,
  VirtualMachine,
} from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { StatusBadge } from "@/components/status-badge"
import { PowerBadge } from "@/components/cells/power-badge"
import { ProblemMarker } from "@/components/problems/badges"
import { problemColumn } from "@/components/columns/problem-column"
import { PlannedChangeMarker } from "@/components/planning/planned-change-badge"
import { dash } from "@/components/cells/dash"
import { numidColumn } from "@/components/cells/numid"
import { ColorBadge } from "@/components/cells/color-badge"
import { platformColumn } from "@/components/cells/platform-cell"
import { eolColumn } from "@/components/cells/eol-cell"
import {
  vulnHostColumn,
  vulnKevColumn,
  vulnScoreColumn,
} from "@/components/columns/vulnerability-columns"
import { osUpdatedColumn } from "@/components/columns/update-columns"
import { lifecycleNextColumn } from "@/components/cells/lifecycle-cell"
import {
  softwareTargetColumn,
  softwareVersionColumn,
} from "@/components/cells/software-version-cell"
import { siteColumn } from "@/components/cells/site-cell"
import { tagsColumn } from "@/components/cells/tag-list"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import { deviceProfilesColumn } from "@/components/columns/device-profile-columns"
import {
  monitoringBucket,
  monitoringFacet,
} from "@/components/columns/monitoring-facet"
import { MixedStatusBadge } from "@/components/monitoring/mixed-status-badge"
import { prtgColumn } from "@/components/columns/prtg-columns"
import { ExternalChips } from "@/components/monitoring/external-chips"
import { ExternalStatusHover } from "@/components/monitoring/external-status"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"
import { availabilityColumn, slaColumn } from "@/components/columns/sla-column"
import type { SlaColumnOpts } from "@/components/columns/sla-column"

// The one source of truth for "a table of virtual machines". Every surface
// that lists VMs - /virtual-machines and the cluster detail page's VM pane -
// builds its columns here so a VM row reads identically everywhere.
// Page-specific columns are spliced around this factory's output; the shared
// cells are never re-authored inline.
//
// Facet meta (useTableFilters) is attached where it makes sense; pages that
// don't render a facet rail simply ignore it.

/** Memory in MB → "x GB" when an even multiple of 1024, else "x MB". */
export function formatMemory(mb: number): string {
  if (mb >= 1024 && mb % 1024 === 0) return `${mb / 1024} GB`
  return `${mb} MB`
}

export type VmColumnId =
  | "numid"
  | "name"
  | "cluster"
  | "group"
  | "status"
  | "problem"
  | "monitoring"
  | "prtg"
  | "sla"
  | "availability"
  | "power"
  | "vcpus"
  | "memory"
  | "disk"
  | "primary_ip"
  | "site"
  | "role"
  | "platform"
  | "eol"
  | "lifecycle_next"
  | "software_version"
  | "software_target"
  | "os_updated"
  | "vulnerabilities"
  | "vuln_kev"
  | "vuln_score"
  | "synced_from"
  | "profiles"
  | "tags"
  | "updated"

const CANONICAL_ORDER: VmColumnId[] = [
  "numid",
  "name",
  "cluster",
  "group",
  "status",
  "problem",
  "monitoring",
  "prtg",
  "sla",
  "availability",
  "power",
  "vcpus",
  "memory",
  "disk",
  "primary_ip",
  "site",
  "role",
  "platform",
  "eol",
  "lifecycle_next",
  "software_version",
  "software_target",
  "os_updated",
  "vulnerabilities",
  "vuln_kev",
  "vuln_score",
  "synced_from",
  "profiles",
  "tags",
  "updated",
]

export interface VmColumnOpts<T extends VirtualMachine = VirtualMachine> {
  /** Drop columns (e.g. the cluster page omits "cluster"). */
  omit?: VmColumnId[]
  /** Keep only these columns (canonical order still applies). */
  include?: VmColumnId[]
  /** Leading checkbox column for bulk selection. */
  selection?: boolean
  /** Leading "#" numid column - gate on `useMe().humanIds`. */
  humanIds?: boolean
  /** Wire tag chips to a page-level tag filter (defaults to inert). */
  tagFilter?: { activeSlugs: Set<string>; onToggle: (slug: string) => void }
  /** Trailing RowActions column. */
  actions?: ActionsColumnOpts<T>
  /** Bulk monitoring roll-ups keyed by VM id; the column only exists when a
   * page fetched them, exactly as on the device list. */
  monitoring?: Record<string, BulkStatusEntry>
  /** PRTG roll-up per VM id, from `usePrtgVmStates()` - enables the hidden
   * "PRTG" column, as on the device list. */
  prtg?: Record<string, PrtgDeviceState>
  /** From `useSlaStatus` - enables the "SLA" and "Availability" columns. */
  sla?: SlaColumnOpts
  /** End-of-life column from the platform's mapping (#8) - pass
   * `useEolSettings().enabled`; the column only exists while it is on. */
  eol?: boolean
  /** Vulnerabilities and its KEV facet column (#451), as on the device
   * list - pass `useVulnSettings().enabled`. */
  vulns?: boolean
  /** Discovery is on: the OS last updated column, hidden until ticked. */
  updates?: boolean
}

export function buildVmColumns<T extends VirtualMachine = VirtualMachine>(
  opts: VmColumnOpts<T> = {}
): ColumnDef<T, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  if (!opts.monitoring) omit.add("monitoring")
  if (!opts.prtg) omit.add("prtg")
  if (!opts.sla) {
    omit.add("sla")
    omit.add("availability")
  }
  // The "#" column only exists where the deployment enables human ids.
  if (!opts.humanIds) omit.add("numid")
  if (!opts.eol) omit.add("eol")
  if (!opts.updates) omit.add("os_updated")
  if (!opts.vulns) {
    omit.add("vulnerabilities")
    omit.add("vuln_kev")
    omit.add("vuln_score")
  }
  const keep = (id: VmColumnId) =>
    !omit.has(id) && (!opts.include || opts.include.includes(id))

  const byId: Record<VmColumnId, () => ColumnDef<T, unknown>> = {
    problem: () => problemColumn<T>("virtualmachine"),
    numid: () => numidColumn<T>({ get: (r) => r.numid }),
    name: () => ({
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5">
          <Link
            to="/virtual-machines/$id"
            params={{ id: row.original.id }}
            className="link font-medium"
          >
            {row.original.name}
          </Link>
          <PlannedChangeMarker
            objectType="api.virtualmachine"
            objectId={row.original.id}
          />
          <ProblemMarker kind="virtualmachine" id={row.original.id} />
        </span>
      ),
    }),
    cluster: () => ({
      id: "cluster",
      header: ({ column }) => <SortHeader column={column} label="Cluster" />,
      accessorFn: (r) => r.cluster.name,
      cell: ({ row }) => (
        <Link
          to="/clusters/$id"
          params={{ id: row.original.cluster.id }}
          className="link text-xs"
        >
          {row.original.cluster.name}
        </Link>
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "Cluster",
          get: (r: T) => r.cluster.name,
        },
      },
    }),
    // The hypervisor's grouping - a vApp, pool or folder - or a hand-made
    // one. Most estates leave it empty, so it reads as a dash there.
    group: () => ({
      id: "group",
      header: ({ column }) => <SortHeader column={column} label="Group" />,
      accessorFn: (r) => r.group?.name ?? "",
      cell: ({ row }) =>
        row.original.group ? (
          <Link
            to="/vm-groups/$id"
            params={{ id: row.original.group.id }}
            className="link text-xs"
          >
            {row.original.group.name}
          </Link>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Group",
          get: (r: T) => r.group?.name ?? "__none__",
          formatValue: (v) => ({
            label: v === "__none__" ? "No group" : String(v),
          }),
        },
      },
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
          formatValue: (_v, r) => ({
            label: r.status?.name ?? "No status",
            color: r.status?.color,
          }),
        },
      },
    }),
    prtg: () => prtgColumn<T>(opts.prtg!),
    sla: () => slaColumn<T>(opts.sla!, (r) => r.id),
    availability: () => availabilityColumn<T>(opts.sla!, (r) => r.id),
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
      meta: { facet: monitoringFacet<T>((r) => opts.monitoring?.[r.id]) },
    }),
    power: () => ({
      id: "power",
      accessorFn: (r) => r.power_state ?? "",
      header: ({ column }) => <SortHeader column={column} label="Power" />,
      cell: ({ row }) =>
        row.original.power_state || row.original.missing_since ? (
          <PowerBadge
            state={row.original.power_state}
            status={row.original.status}
            missingSince={row.original.missing_since}
            source={row.original.synced_from}
          />
        ) : (
          dash
        ),
      meta: {
        field: "power_state",
        facet: {
          kind: "enum",
          label: "Power",
          get: (r: T) => r.power_state ?? "__none__",
          formatValue: (v) => ({
            label:
              v === "running"
                ? "Powered on"
                : v === "stopped"
                  ? "Powered off"
                  : v === "__none__"
                    ? "Not tracked"
                    : String(v),
          }),
        },
      },
    }),
    synced_from: () => ({
      id: "synced_from",
      accessorFn: (r) => r.synced_from ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="Synced from" />
      ),
      cell: ({ row }) =>
        row.original.synced_from ? (
          // A foreign key, so it reads as a link like every other one. It
          // was an outline chip, which drew a pill round a value in a column
          // of plain text and looked like the row had been singled out.
          <Link
            to="/virtualization-sources/$id"
            params={{ id: row.original.synced_from_id! }}
            className="link text-xs"
          >
            {row.original.synced_from}
          </Link>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Synced from",
          get: (r: T) => r.synced_from ?? "__none__",
          formatValue: (v) => ({
            label: v === "__none__" ? "Not synced" : String(v),
          }),
        },
      },
    }),
    vcpus: () => ({
      id: "vcpus",
      accessorKey: "vcpus",
      header: ({ column }) => <SortHeader column={column} label="vCPUs" />,
      cell: ({ row }) =>
        row.original.vcpus != null ? (
          <span className="num text-xs">{row.original.vcpus}</span>
        ) : (
          dash
        ),
    }),
    memory: () => ({
      id: "memory",
      accessorKey: "memory_mb",
      header: ({ column }) => <SortHeader column={column} label="Memory" />,
      cell: ({ row }) =>
        row.original.memory_mb != null ? (
          <span className="num text-xs">
            {formatMemory(row.original.memory_mb)}
          </span>
        ) : (
          dash
        ),
    }),
    disk: () => ({
      id: "disk",
      accessorKey: "disk_gb",
      header: ({ column }) => <SortHeader column={column} label="Disk" />,
      cell: ({ row }) =>
        row.original.disk_gb != null ? (
          <span className="num text-xs">{row.original.disk_gb} GB</span>
        ) : (
          dash
        ),
    }),
    primary_ip: () => ({
      id: "primary_ip",
      header: "Primary IP",
      accessorFn: (r) => r.primary_ip?.ip_address ?? "",
      cell: ({ row }) =>
        row.original.primary_ip ? (
          <Link
            to="/ips/$id"
            params={{ id: row.original.primary_ip.id }}
            className="link font-mono text-xs"
          >
            {row.original.primary_ip.ip_address}
          </Link>
        ) : (
          dash
        ),
    }),
    site: () => siteColumn<T>({ get: (r) => r.site, className: "text-xs" }),
    role: () => ({
      id: "role",
      header: ({ column }) => <SortHeader column={column} label="Role" />,
      accessorFn: (r) => r.role?.name ?? "",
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
          formatValue: (_v, r) => ({
            label: r.role?.name ?? "No role",
            color: r.role?.color,
          }),
        },
      },
    }),
    platform: () =>
      platformColumn<T>({ get: (r) => r.platform, className: "text-xs" }),
    eol: () => eolColumn<T>({ get: (r) => r.platform?.eol }),
    // Open vulnerability records (#451), annotated on the table row.
    os_updated: () =>
      osUpdatedColumn<T>({ get: (r) => r.os_updated_on, hidden: true }),
    vulnerabilities: () => vulnHostColumn<T>((r) => r.vulnerabilities),
    vuln_kev: () => vulnKevColumn<T>((r) => r.vulnerabilities),
    // The top open score, coloured by its severity (#451).
    vuln_score: () =>
      vulnScoreColumn<T>("virtual_machine", (r) => r.vulnerability_summary),
    // The platform's effective end of life (#436); hidden by default.
    lifecycle_next: () =>
      lifecycleNextColumn<T>({ get: (r) => r.lifecycle_next }),
    software_version: () =>
      softwareVersionColumn<T>({ get: (r) => r.software_version }),
    software_target: () =>
      softwareTargetColumn<T>({
        target: (r) => r.platform?.target_version,
        version: (r) => r.software_version,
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
