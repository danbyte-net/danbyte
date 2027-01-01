import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { TrayType } from "@/lib/api"
import { sizeText } from "@/lib/tray-types"
import { dash } from "@/components/cells/dash"
import { numidColumn } from "@/components/cells/numid"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { PlannedChangeMarker } from "@/components/planning/planned-change-badge"
import { Badge } from "@/components/ui/badge"

// The one source of truth for "a table of tray types".

export interface TrayTypeColumnOpts {
  /** Leading checkbox column for bulk selection. */
  selection?: boolean
  /** Leading "#" numid column - gate on `useMe().humanIds`. */
  humanIds?: boolean
  /** Trailing RowActions column. */
  actions?: ActionsColumnOpts<TrayType>
}

/** "Default", with its site when it has one. */
export function DefaultBadge({
  type,
}: {
  type: Pick<TrayType, "is_default" | "owning_site">
}) {
  if (!type.is_default) return null
  return (
    <Badge variant="secondary">
      {type.owning_site ? `Default of ${type.owning_site.name}` : "Default"}
    </Badge>
  )
}

export function buildTrayTypeColumns(
  opts: TrayTypeColumnOpts = {}
): ColumnDef<TrayType>[] {
  return [
    ...(opts.selection ? [selectionColumn<TrayType>()] : []),
    ...(opts.humanIds ? [numidColumn<TrayType>({ get: (r) => r.numid })] : []),
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5">
          <Link
            to="/tray-types/$id"
            params={{ id: row.original.id }}
            className="link font-medium"
          >
            {row.original.name}
          </Link>
          <DefaultBadge type={row.original} />
          <PlannedChangeMarker
            objectType="api.traytype"
            objectId={row.original.id}
          />
        </span>
      ),
    },
    {
      id: "site",
      accessorFn: (r) => r.owning_site?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      cell: ({ row }) => (
        <span className="text-xs">
          {row.original.owning_site?.name ?? "All sites"}
        </span>
      ),
      meta: { field: "owning_site" },
    },
    {
      id: "level",
      accessorKey: "level_display",
      header: ({ column }) => <SortHeader column={column} label="Level" />,
      cell: ({ row }) => (
        <span className="text-xs">{row.original.level_display}</span>
      ),
      meta: { field: "level" },
    },
    {
      id: "kind",
      accessorKey: "kind",
      header: ({ column }) => <SortHeader column={column} label="Kind" />,
      cell: ({ row }) =>
        row.original.kind ? (
          <span className="text-xs">{row.original.kind}</span>
        ) : (
          dash
        ),
    },
    {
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
    },
    {
      id: "lanes",
      accessorFn: (r) => r.lanes.map((l) => l.name).join(", "),
      header: "Lanes",
      cell: ({ row }) =>
        row.original.lanes.length ? (
          <span className="line-clamp-1 text-xs">
            {row.original.lanes.map((l) => l.name).join(", ")}
          </span>
        ) : (
          dash
        ),
      meta: { field: "lanes" },
    },
    {
      id: "trays",
      accessorKey: "tray_count",
      header: ({ column }) => <SortHeader column={column} label="Trays" />,
      cell: ({ row }) => (
        <span className="num text-xs">{row.original.tray_count}</span>
      ),
    },
    {
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) => (
        <span className="line-clamp-1 block text-muted-foreground">
          {row.original.description || "-"}
        </span>
      ),
    },
    timeAgoColumn<TrayType>({
      id: "updated",
      header: "Updated",
      get: (r) => r.updated_at,
      align: "right",
    }),
    ...(opts.actions ? [actionsColumn<TrayType>(opts.actions)] : []),
  ]
}
