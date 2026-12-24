import { type ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"
import { CornerDownRight } from "lucide-react"

import type {
  BulkStatusEntry,
  ComplianceViolation,
  CustomField,
  Prefix,
} from "@/lib/api"
import { PlannedChangeMarker } from "@/components/planning/planned-change-badge"
import { SortHeader, selectionColumn } from "@/components/data-table"
import {
  monitoringBucket,
  monitoringFacet,
} from "@/components/columns/monitoring-facet"
import { DhcpBadge } from "@/components/dhcp-badge"
import { StatusBadge } from "@/components/status-badge"
import { MixedStatusBadge } from "@/components/monitoring/mixed-status-badge"
import { availabilityColumn, slaColumn } from "@/components/columns/sla-column"
import type { SlaColumnOpts } from "@/components/columns/sla-column"
import { ExternalChips } from "@/components/monitoring/external-chips"
import { ExternalStatusHover } from "@/components/monitoring/external-status"
import { ViolationBadge } from "@/components/compliance/violation-badge"
import { dash } from "@/components/cells/dash"
import { UtilCell } from "@/components/cells/util-cell"
import { ColorBadge } from "@/components/cells/color-badge"
import { VlanBadge } from "@/components/cells/vlan-badge"
import { siteColumn } from "@/components/cells/site-cell"
import { vrfColumn } from "@/components/cells/vrf-cell"
import { tagsColumn } from "@/components/cells/tag-list"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { customFieldColumns } from "@/components/columns/auto-columns"
import {
  actionsColumn,
  type ActionsColumnOpts,
} from "@/components/columns/actions-column"

// The one source of truth for "a table of prefixes". Every surface that
// lists prefixes - /prefixes, the VLAN/VRF/Site detail panes, the monitoring
// configuration tab - builds its columns here so a prefix row reads
// identically everywhere. Page-specific columns (e.g. monitoring engine
// bindings) are spliced around this factory's output; the shared cells are
// never re-authored inline.
//
// Facet meta (useTableFilters) is attached where it makes sense; pages that
// don't render a facet rail simply ignore it.

export type PrefixColumnId =
  | "cidr"
  | "family"
  | "status"
  | "role"
  | "dhcp"
  | "monitoring"
  | "sla"
  | "availability"
  | "vrf"
  | "vlan"
  | "zone"
  | "site"
  | "gateway"
  | "description"
  | "utilisation"
  | "tags"
  | "updated"

const CANONICAL_ORDER: PrefixColumnId[] = [
  "cidr",
  "family",
  "status",
  "role",
  "dhcp",
  "monitoring",
  "sla",
  "availability",
  "vrf",
  "vlan",
  "zone",
  "site",
  "gateway",
  "description",
  "utilisation",
  "tags",
  "updated",
]

export interface PrefixColumnOpts<T extends Prefix = Prefix> {
  /** Drop columns (e.g. the VRF page omits "vrf", the Site page "site"). */
  omit?: PrefixColumnId[]
  /** Keep only these columns (canonical order still applies). */
  include?: PrefixColumnId[]
  /** Emit exactly these columns in exactly this sequence, overriding the
   * canonical order. For a surface that genuinely leads with a different
   * column - the compliance affected-objects table puts Utilisation third. */
  order?: PrefixColumnId[]
  /** Leading checkbox column for bulk selection. */
  selection?: boolean
  /** Depth chevrons for the nested list view (rows carry `_depth`). */
  nested?: boolean
  /** Compliance violation badges on the CIDR cell. */
  violations?: Map<string, ComplianceViolation[]>
  /** Monitoring status per prefix id - enables the "Monitoring" column. */
  monitoring?: Record<string, BulkStatusEntry>
  /** From `useSlaStatus` - enables the "SLA" and "Availability" columns. */
  sla?: SlaColumnOpts
  /** One column per tenant custom field (hidden by default via Columns menu). */
  cfDefs?: CustomField[]
  /** Wire tag chips to a page-level tag filter (defaults to inert). */
  tagFilter?: { activeSlugs: Set<string>; onToggle: (slug: string) => void }
  /** Hidden VRF column so DataTable can group by "vrfName". */
  vrfGroupColumn?: boolean
  /** Hidden site column so DataTable can group by "siteGroup". */
  siteGroupColumn?: boolean
  /** Trailing RowActions column. */
  actions?: ActionsColumnOpts<T>
}

export function buildPrefixColumns<T extends Prefix = Prefix>(
  opts: PrefixColumnOpts<T> = {}
): ColumnDef<T, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  // The Monitoring column only exists when the page fetched bulk status.
  if (!opts.monitoring) omit.add("monitoring")
  if (!opts.sla) {
    omit.add("sla")
    omit.add("availability")
  }
  const keep = (id: PrefixColumnId) =>
    !omit.has(id) && (!opts.include || opts.include.includes(id))

  const byId: Record<PrefixColumnId, () => ColumnDef<T, unknown>> = {
    cidr: () => ({
      id: "cidr",
      accessorKey: "cidr",
      header: ({ column }) => <SortHeader column={column} label="Prefix" />,
      cell: ({ row }) => {
        const depth = opts.nested
          ? ((row.original as Prefix & { _depth?: number })._depth ?? 0)
          : 0
        return (
          <div className="flex items-center gap-0.5">
            {/* One CornerDownRight per depth level - additive so the tree
                depth reads at a glance: /16 → /24 → /26 → /30 shows as 0,
                1, 2, 3 chevrons. */}
            {Array.from({ length: depth }, (_, i) => (
              <CornerDownRight
                key={i}
                aria-hidden
                className="h-3 w-3 shrink-0 text-muted-foreground/40"
              />
            ))}
            <Link
              to="/prefixes/$id"
              params={{ id: row.original.id }}
              className="link font-mono font-medium"
            >
              {row.original.cidr}
            </Link>
            {opts.violations && (
              <ViolationBadge
                objectId={row.original.id}
                map={opts.violations}
              />
            )}
            <PlannedChangeMarker
              objectType="api.prefix"
              objectId={row.original.id}
            />
          </div>
        )
      },
    }),
    family: () => ({
      id: "family",
      accessorFn: (r) => (r.family ? String(r.family) : ""),
      header: "Family",
      cell: ({ row }) =>
        row.original.family === 6
          ? "IPv6"
          : row.original.family === 4
            ? "IPv4"
            : dash,
      meta: {
        facet: {
          kind: "enum",
          label: "Family",
          get: (r: T) => (r.family ? String(r.family) : "__none__"),
          formatValue: (v) => ({
            label: v === "6" ? "IPv6" : v === "4" ? "IPv4" : "Unknown",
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
          formatValue: (_v, sample) => ({
            label: sample.status?.name ?? "No status",
            color: sample.status?.color,
            textColor: sample.status?.text_color,
          }),
        },
      },
    }),
    role: () => ({
      id: "role",
      accessorFn: (r) => r.role?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Role" />,
      cell: ({ row }) =>
        row.original.role ? (
          <ColorBadge
            name={row.original.role.name}
            color={row.original.role.color || undefined}
          />
        ) : (
          dash
        ),
      meta: {
        label: "Role",
        facet: {
          kind: "enum",
          label: "Role",
          get: (r: T) => r.role?.id ?? "__none__",
          formatValue: (_v, sample) => ({
            label: sample.role?.name ?? "No role",
            color: sample.role?.color || undefined,
            textColor: sample.role?.text_color || undefined,
          }),
        },
      },
    }),
    dhcp: () => ({
      id: "dhcp",
      accessorFn: (r) => (r.dhcp ? "scope" : ""),
      header: ({ column }) => <SortHeader column={column} label="DHCP" />,
      cell: ({ row }) =>
        row.original.dhcp ? <DhcpBadge state="scope" /> : dash,
      meta: {
        facet: {
          kind: "enum",
          label: "DHCP",
          get: (r: T) => (r.dhcp ? "scope" : "__none__"),
          formatValue: (v) => ({ label: v === "scope" ? "DHCP scope" : "-" }),
        },
      },
    }),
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
      // The rollup is a facet like any status: the rail lists the observed
      // states and the badge in the row toggles its bucket. A split badge
      // (checks in more than one state) is its own "Mixed" bucket rather than
      // hiding under its worst state, and rows with no rollup read as "Not
      // monitored" like the "No status" bucket next door.
      meta: {
        facet: monitoringFacet<T>((r) => opts.monitoring?.[r.id]),
      },
    }),
    vrf: () => vrfColumn<T>({ get: (p) => p.vrf }),
    vlan: () => ({
      id: "vlan",
      accessorFn: (r) => (r.vlan ? `${r.vlan.vlan_id} · ${r.vlan.name}` : ""),
      header: ({ column }) => <SortHeader column={column} label="VLAN" />,
      cell: ({ row }) => {
        const v = row.original.vlan
        return v ? <VlanBadge vlan={v} /> : dash
      },
      meta: {
        facet: {
          kind: "enum",
          label: "VLAN",
          get: (r: T) => r.vlan?.id ?? "__none__",
          formatValue: (_v, sample) => ({
            label: sample.vlan
              ? `${sample.vlan.vlan_id} · ${sample.vlan.name}`
              : "No VLAN",
          }),
        },
      },
    }),
    zone: () => ({
      id: "zone",
      accessorFn: (r) => r.vlan?.zone?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Zone" />,
      cell: ({ row }) => {
        const z = row.original.vlan?.zone
        return z ? (
          <ColorBadge name={z.name} color={z.color || undefined} />
        ) : (
          dash
        )
      },
      meta: {
        field: "vlan.zone",
        facet: {
          kind: "enum",
          label: "Zone",
          get: (r: T) => r.vlan?.zone?.id ?? "__none__",
          formatValue: (_v, sample) => ({
            label: sample.vlan?.zone?.name ?? "No zone",
          }),
        },
      },
    }),
    site: () => siteColumn<T>({ get: (p) => p.site }),
    gateway: () => ({
      id: "gateway",
      accessorKey: "gateway",
      header: "Gateway",
      cell: ({ row }) =>
        row.original.gateway ? (
          <span className="font-mono text-xs text-muted-foreground">
            {row.original.gateway}
          </span>
        ) : (
          dash
        ),
    }),
    description: () => ({
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) => (
        <span className="block whitespace-nowrap text-muted-foreground">
          {row.original.description || "-"}
        </span>
      ),
    }),
    utilisation: () => ({
      id: "utilisation",
      accessorKey: "utilisation_pct",
      header: ({ column }) => (
        <SortHeader column={column} label="Utilization" />
      ),
      cell: ({ row }) => <UtilCell pct={row.original.utilisation_pct} />,
      meta: {
        facet: {
          kind: "range",
          label: "Utilization",
          get: (r: T) => r.utilisation_pct,
          min: 0,
          max: 100,
          unit: "%",
        },
        // Export the percentage as displayed, not the bare number.
        export: {
          value: (r) =>
            r.utilisation_pct == null ? "" : `${r.utilisation_pct}%`,
        },
      },
    }),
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
  for (const id of opts.order ?? CANONICAL_ORDER.filter(keep))
    cols.push(byId[id]())

  // One column per tenant custom field. Values come from the prefix's
  // custom_fields blob; hide any you don't want via the Columns menu. Each
  // carries an enum facet over its observed values, so the filter rail
  // adapts to whatever custom fields the tenant defined.
  cols.push(...customFieldColumns<T>(opts.cfDefs ?? [], { facet: true }))

  if (opts.vrfGroupColumn) {
    cols.push({
      // Kept as a column so TanStack's grouping can key on it, but hidden
      // by default (see initialColumnVisibility) - the VRF group banner
      // already prints the name above each section, so repeating it on
      // every row is dead weight. User can re-show via the Columns menu.
      id: "vrfName",
      accessorFn: (r) => r.vrf?.name ?? "Global",
      header: "VRF",
      cell: ({ row }) => row.original.vrf?.name ?? "Global",
      meta: {
        field: "vrf",
        facet: {
          kind: "enum",
          label: "VRF",
          get: (r: T) => r.vrf?.id ?? "__global__",
          formatValue: (_v, sample) => ({
            label: sample.vrf?.name ?? "Global",
            color: sample.vrf?.color ?? undefined,
          }),
        },
      },
    })
  }

  if (opts.siteGroupColumn) {
    cols.push({
      id: "siteGroup",
      accessorFn: (r) => r.site?.id ?? "",
      header: "Site group",
      enableHiding: false,
      cell: () => null,
    })
  }

  if (opts.actions) cols.push(actionsColumn<T>(opts.actions))
  return cols
}
