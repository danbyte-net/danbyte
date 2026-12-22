import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { Station, StationMember } from "@/lib/api"
import { fmtMm } from "@/lib/din-geometry"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { StatusBadge } from "@/components/status-badge"
import { PlannedChangeMarker } from "@/components/planning/planned-change-badge"
import { Badge } from "@/components/ui/badge"
import { dash } from "@/components/cells/dash"
import { numidColumn } from "@/components/cells/numid"
import { ColorBadge } from "@/components/cells/color-badge"
import { siteColumn } from "@/components/cells/site-cell"
import { tagsColumn } from "@/components/cells/tag-list"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"

// The one source of truth for "a table of PLC stations" (#570) and for "a
// station's slots". /stations and any embedded station pane build their
// columns here; the station page's Slots table builds its rows' columns
// from buildStationSlotColumns.

export type StationColumnId =
  | "numid"
  | "name"
  | "site"
  | "controller"
  | "modules"
  | "tags"
  | "description"
  | "updated"

const CANONICAL_ORDER: StationColumnId[] = [
  "numid",
  "name",
  "site",
  "controller",
  "modules",
  "tags",
  "description",
  "updated",
]

export interface StationColumnOpts<T extends Station = Station> {
  omit?: StationColumnId[]
  include?: StationColumnId[]
  selection?: boolean
  humanIds?: boolean
  tagFilter?: { activeSlugs: Set<string>; onToggle: (slug: string) => void }
  actions?: ActionsColumnOpts<T>
}

export function buildStationColumns<T extends Station = Station>(
  opts: StationColumnOpts<T> = {}
): ColumnDef<T, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  if (!opts.humanIds) omit.add("numid")
  const keep = (id: StationColumnId) =>
    !omit.has(id) && (!opts.include || opts.include.includes(id))

  const byId: Record<StationColumnId, () => ColumnDef<T, unknown>> = {
    numid: () => numidColumn<T>({ get: (r) => r.numid }),
    name: () => ({
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
          <Link
            to="/stations/$id"
            params={{ id: row.original.id }}
            className="link font-medium"
          >
            {row.original.name}
          </Link>
          <PlannedChangeMarker
            objectType="api.station"
            objectId={row.original.id}
          />
        </span>
      ),
    }),
    site: () => ({
      ...siteColumn<T>({ get: (r) => r.site, className: "text-xs" }),
      meta: {
        facet: {
          kind: "enum",
          label: "Site",
          get: (r: T) => r.site?.id ?? "__none__",
          formatValue: (_v, r) => ({ label: r.site?.name ?? "No site" }),
        },
      },
    }),
    controller: () => ({
      id: "controller",
      accessorFn: (r) => r.controller?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Controller" />,
      cell: ({ row }) =>
        row.original.controller ? (
          <Link
            to="/devices/$id"
            params={{ id: row.original.controller.id }}
            className="link text-xs whitespace-nowrap"
          >
            {row.original.controller.name}
          </Link>
        ) : row.original.controller_hidden ? (
          <span className="text-xs text-muted-foreground">Hidden</span>
        ) : (
          dash
        ),
    }),
    modules: () => ({
      id: "modules",
      accessorKey: "member_count",
      header: ({ column }) => <SortHeader column={column} label="Modules" />,
      cell: ({ row }) => (
        <span className="num text-xs">{row.original.member_count}</span>
      ),
    }),
    tags: () =>
      tagsColumn<T>({
        getTags: (r) => r.tags,
        activeSlugs: opts.tagFilter?.activeSlugs,
        onToggle: opts.tagFilter?.onToggle,
      }),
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

// ── a station's slots ───────────────────────────────────────────────────────

export type StationSlotColumnId =
  | "slot"
  | "name"
  | "type"
  | "part"
  | "serial"
  | "firmware"
  | "status"
  | "role"
  | "io"
  | "rail"

const SLOT_ORDER: StationSlotColumnId[] = [
  "slot",
  "name",
  "type",
  "part",
  "serial",
  "firmware",
  "status",
  "role",
  "io",
  "rail",
]

export interface StationSlotColumnOpts<
  T extends StationMember = StationMember,
> {
  omit?: StationSlotColumnId[]
  actions?: ActionsColumnOpts<T>
}

/** One row per slot: the module's device, its type and order number, its
 * serial and firmware, its state, its I/O and where it hangs. */
export function buildStationSlotColumns<
  T extends StationMember = StationMember,
>(opts: StationSlotColumnOpts<T> = {}): ColumnDef<T, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  const mono = (v: string) =>
    v ? <span className="font-mono text-xs">{v}</span> : dash

  const byId: Record<StationSlotColumnId, () => ColumnDef<T, unknown>> = {
    slot: () => ({
      id: "slot",
      accessorKey: "slot",
      header: ({ column }) => <SortHeader column={column} label="Slot" />,
      cell: ({ row }) => (
        <span className="num text-xs">{row.original.slot}</span>
      ),
    }),
    name: () => ({
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
          <Link
            to="/devices/$id"
            params={{ id: row.original.id }}
            className="link font-medium"
          >
            {row.original.name}
          </Link>
          {row.original.is_controller && (
            <Badge variant="secondary">Controller</Badge>
          )}
        </span>
      ),
    }),
    type: () => ({
      id: "type",
      accessorFn: (r) => r.device_type?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) =>
        row.original.device_type ? (
          <Link
            to="/device-types/$id"
            params={{ id: row.original.device_type.id }}
            className="link text-xs whitespace-nowrap"
          >
            {row.original.device_type.name}
          </Link>
        ) : (
          dash
        ),
    }),
    part: () => ({
      id: "part",
      accessorFn: (r) => r.device_type?.part_number ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="Order number" />
      ),
      cell: ({ row }) => mono(row.original.device_type?.part_number ?? ""),
    }),
    serial: () => ({
      id: "serial",
      accessorKey: "serial_number",
      header: ({ column }) => <SortHeader column={column} label="Serial" />,
      cell: ({ row }) => mono(row.original.serial_number),
    }),
    firmware: () => ({
      id: "firmware",
      accessorKey: "software_version",
      header: ({ column }) => <SortHeader column={column} label="Firmware" />,
      cell: ({ row }) => mono(row.original.software_version),
    }),
    status: () => ({
      id: "status",
      accessorFn: (r) => r.status?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Status" />,
      cell: ({ row }) => <StatusBadge status={row.original.status} />,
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
    }),
    io: () => ({
      id: "io",
      accessorFn: (r) => r.device_type?.io_summary ?? "",
      header: ({ column }) => <SortHeader column={column} label="I/O" />,
      cell: ({ row }) =>
        row.original.device_type?.io_summary ? (
          <span className="text-xs whitespace-nowrap">
            {row.original.device_type.io_summary}
          </span>
        ) : (
          dash
        ),
    }),
    rail: () => ({
      id: "rail",
      accessorFn: (r) => r.din_rail?.label ?? "",
      header: ({ column }) => <SortHeader column={column} label="Rail" />,
      cell: ({ row }) => {
        const m = row.original
        if (!m.din_rail || !m.cabinet) return dash
        return (
          <span className="inline-flex items-baseline gap-1.5 text-xs whitespace-nowrap">
            <Link
              to="/cabinets/$id"
              params={{ id: m.cabinet.id }}
              className="link"
            >
              {m.cabinet.name}
            </Link>
            <span className="font-medium">{m.din_rail.label}</span>
            {m.din_offset_mm != null && (
              <span className="num text-muted-foreground">
                {fmtMm(m.din_offset_mm)} mm
              </span>
            )}
          </span>
        )
      },
    }),
  }

  const cols: ColumnDef<T, unknown>[] = []
  for (const id of SLOT_ORDER) if (!omit.has(id)) cols.push(byId[id]())
  if (opts.actions) cols.push(actionsColumn<T>(opts.actions))
  return cols
}
