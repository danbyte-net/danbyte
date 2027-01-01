import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { CableTrayRow, TrayFill } from "@/lib/api"
import { sizeText } from "@/lib/tray-types"
import { dash } from "@/components/cells/dash"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { Badge } from "@/components/ui/badge"

// The one source of truth for "a table of cable trays".

export type CableTrayColumnId =
  | "name"
  | "tray_type"
  | "floor_plan"
  | "site"
  | "level"
  | "kind"
  | "size"
  | "lanes"
  | "cables"
  | "fill"
  | "description"
  | "updated"

const CANONICAL_ORDER: CableTrayColumnId[] = [
  "name",
  "tray_type",
  "floor_plan",
  "site",
  "level",
  "size",
  "lanes",
  "cables",
  "fill",
  "kind",
  "description",
  "updated",
]

export interface CableTrayColumnOpts {
  /** Drop columns. */
  omit?: CableTrayColumnId[]
  /** Leading checkbox column for bulk selection. */
  selection?: boolean
  /** How full the page's trays are, by id; asked for after the rows. */
  fill?: ReadonlyMap<string, TrayFill>
  /** Trailing RowActions column. */
  actions?: ActionsColumnOpts<CableTrayRow>
}

/** How full a tray is: its fullest lane. */
export function TrayFillCell({ fill }: { fill: TrayFill | undefined }) {
  if (!fill) return dash
  if (fill.too_full) return <Badge variant="warning">Too full</Badge>
  return <span className="num text-xs">{Math.round(fill.full_percent)}%</span>
}

/** "12"; with cables the reader may not view, "12 + 3 hidden". */
export function TrayCableCount({
  tray,
}: {
  tray: Pick<CableTrayRow, "cable_count" | "hidden_cable_count">
}) {
  return (
    <span className="num text-xs whitespace-nowrap">
      {tray.cable_count}
      {tray.hidden_cable_count > 0 && (
        <span className="text-muted-foreground">
          {" "}
          + {tray.hidden_cable_count} hidden
        </span>
      )}
    </span>
  )
}

const NONE = "__none__"

export function buildCableTrayColumns(
  opts: CableTrayColumnOpts = {}
): ColumnDef<CableTrayRow>[] {
  const omit = new Set(opts.omit ?? [])
  const byId: Record<CableTrayColumnId, () => ColumnDef<CableTrayRow>> = {
    name: () => ({
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <Link
          to="/cable-trays/$id"
          params={{ id: row.original.id }}
          className="link font-medium"
        >
          {row.original.name || "Tray"}
        </Link>
      ),
    }),
    tray_type: () => ({
      id: "tray_type",
      accessorFn: (r) => r.tray_type?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) =>
        row.original.tray_type ? (
          <Link
            to="/tray-types/$id"
            params={{ id: row.original.tray_type.id }}
            className="link text-xs"
          >
            {row.original.tray_type.name}
          </Link>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Type",
          get: (r: CableTrayRow) => r.tray_type?.id ?? NONE,
          formatValue: (v, r) => ({
            label: v === NONE ? "No type" : (r.tray_type?.name ?? v),
          }),
        },
      },
    }),
    floor_plan: () => ({
      id: "floor_plan",
      accessorFn: (r) => r.floor_plan?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Floor plan" />,
      cell: ({ row }) =>
        row.original.floor_plan ? (
          <Link
            to="/floorplans/$id"
            params={{ id: row.original.floor_plan.id }}
            search={{ tray: row.original.id }}
            className="link text-xs"
          >
            {row.original.floor_plan.name}
          </Link>
        ) : (
          <span className="text-xs text-muted-foreground">Hidden</span>
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Floor plan",
          get: (r: CableTrayRow) => r.floor_plan?.id ?? NONE,
          formatValue: (v, r) => ({ label: r.floor_plan?.name ?? v }),
        },
      },
    }),
    site: () => ({
      id: "site",
      accessorFn: (r) => r.site?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      cell: ({ row }) =>
        row.original.site ? (
          <Link
            to="/sites/$id"
            params={{ id: row.original.site.id }}
            className="link text-xs"
          >
            {row.original.site.name}
          </Link>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Site",
          get: (r: CableTrayRow) => r.site?.id ?? NONE,
          formatValue: (v, r) => ({
            label: v === NONE ? "No site" : (r.site?.name ?? v),
          }),
        },
      },
    }),
    level: () => ({
      id: "level",
      accessorKey: "level_display",
      header: ({ column }) => <SortHeader column={column} label="Level" />,
      cell: ({ row }) => (
        <span className="text-xs">{row.original.level_display}</span>
      ),
      meta: {
        field: "level",
        facet: {
          kind: "enum",
          label: "Level",
          get: (r: CableTrayRow) => r.level,
          formatValue: (_v, r) => ({ label: r.level_display }),
        },
      },
    }),
    kind: () => ({
      id: "kind",
      accessorKey: "kind",
      header: ({ column }) => <SortHeader column={column} label="Kind" />,
      cell: ({ row }) =>
        row.original.kind ? (
          <span className="text-xs">{row.original.kind}</span>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Kind",
          get: (r: CableTrayRow) => r.kind || NONE,
          formatValue: (v) => ({ label: v === NONE ? "No kind" : v }),
        },
      },
    }),
    size: () => ({
      id: "size",
      accessorFn: (r) => r.width_mm ?? undefined,
      header: ({ column }) => <SortHeader column={column} label="Size" />,
      cell: ({ row }) => {
        const text = sizeText(row.original)
        return text ? (
          <span className="num text-xs whitespace-nowrap">{text}</span>
        ) : (
          dash
        )
      },
      meta: { field: "width_mm" },
    }),
    lanes: () => ({
      id: "lanes",
      accessorFn: (r) => r.lane_names.join(", "),
      enableSorting: false,
      header: "Lanes",
      cell: ({ row }) =>
        row.original.lane_names.length ? (
          <span className="line-clamp-1 text-xs">
            {row.original.lane_names.join(", ")}
          </span>
        ) : (
          dash
        ),
      meta: { field: "lane_names" },
    }),
    cables: () => ({
      id: "cables",
      accessorKey: "cable_count",
      enableSorting: false,
      header: "Cables",
      cell: ({ row }) => <TrayCableCount tray={row.original} />,
      meta: { field: "cable_count" },
    }),
    fill: () => ({
      id: "fill",
      accessorFn: (r) => opts.fill?.get(r.id)?.full_percent,
      enableSorting: false,
      header: "Fill",
      cell: ({ row }) => (
        <TrayFillCell fill={opts.fill?.get(row.original.id)} />
      ),
    }),
    description: () => ({
      id: "description",
      accessorKey: "description",
      enableSorting: false,
      header: "Description",
      cell: ({ row }) => (
        <span className="line-clamp-1 block text-muted-foreground">
          {row.original.description || "-"}
        </span>
      ),
    }),
    updated: () =>
      timeAgoColumn<CableTrayRow>({
        id: "updated",
        header: "Updated",
        get: (r) => r.updated_at,
        align: "right",
      }),
  }
  return [
    ...(opts.selection ? [selectionColumn<CableTrayRow>()] : []),
    ...CANONICAL_ORDER.filter((id) => !omit.has(id)).map((id) => byId[id]()),
    ...(opts.actions ? [actionsColumn<CableTrayRow>(opts.actions)] : []),
  ]
}
