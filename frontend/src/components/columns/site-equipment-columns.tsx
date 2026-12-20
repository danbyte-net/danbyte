import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { SiteEquipmentRow } from "@/lib/api"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { expectedOnColumn } from "@/components/cells/expected-on"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { StatusBadge } from "@/components/status-badge"
import { OnTheWay } from "@/components/delivery-bits"

/** The Equipment tab of a site: devices and parts in one table, grouped by
 * where they stand (docs/models/site.md). */

type Row = SiteEquipmentRow
type Column = ColumnDef<Row, unknown>

function text(
  id: string,
  label: string,
  get: (r: Row) => string,
  className = "text-xs"
): Column {
  return {
    id,
    accessorFn: (r) => get(r) || undefined,
    sortUndefined: "last",
    header: ({ column }) => <SortHeader column={column} label={label} />,
    cell: ({ row }) => {
      const v = get(row.original)
      return v ? <span className={className}>{v}</span> : dash
    },
    meta: { label, export: { value: get } },
  }
}

/** Where a row is: its rack and unit, the device it is on, or its place in
 * the stock. */
export function equipmentPlace(r: Row): string {
  if (r.rack)
    return r.position != null ? `${r.rack.name} · U${r.position}` : r.rack.name
  return r.device?.name ?? r.location?.name ?? ""
}

export function buildSiteEquipmentColumns({
  selection,
}: {
  selection: boolean
}): Column[] {
  return [
    ...(selection ? [selectionColumn<Row>()] : []),
    {
      id: "group",
      accessorKey: "group",
      header: "Group",
      enableHiding: false,
      meta: { label: "Group" },
    },
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row: { original: r } }) => {
        const device = r.kind === "device" ? r.id : r.device?.id
        return device ? (
          <Link
            to="/devices/$id"
            params={{ id: device }}
            className="link font-medium whitespace-nowrap"
          >
            {r.name}
          </Link>
        ) : (
          <span className="font-medium whitespace-nowrap">{r.name}</span>
        )
      },
    },
    text("type", "Type", (r) => r.type?.name || r.part_id),
    {
      id: "role",
      accessorFn: (r) => r.role?.name,
      sortUndefined: "last",
      header: ({ column }) => <SortHeader column={column} label="Role" />,
      cell: ({ row: { original: r } }) =>
        r.role ? (
          <ColorBadge name={r.role.name} color={r.role.color || undefined} />
        ) : (
          dash
        ),
      meta: {
        label: "Role",
        export: { value: (r: Row) => r.role?.name ?? "" },
      },
    },
    {
      id: "status",
      accessorFn: (r) => r.status?.name,
      sortUndefined: "last",
      header: ({ column }) => <SortHeader column={column} label="Status" />,
      cell: ({ row }) => <StatusBadge status={row.original.status} />,
      meta: {
        label: "Status",
        export: { value: (r: Row) => r.status?.name ?? "" },
      },
    },
    (() => {
      const c = expectedOnColumn<Row>()
      return { ...c, meta: { ...c.meta, defaultHidden: false } }
    })(),
    {
      id: "delivery",
      accessorFn: (r) => r.delivery?.from ?? "",
      header: ({ column }) => <SortHeader column={column} label="Delivery" />,
      cell: ({ row }) =>
        row.original.delivery ? (
          <OnTheWay badge={row.original.delivery} compact />
        ) : (
          dash
        ),
      meta: {
        label: "Delivery",
        export: {
          value: (r: Row) =>
            r.delivery ? `#${r.delivery.numid ?? ""} ${r.delivery.from}` : "",
        },
      },
    },
    text("order_ref", "Order", (r) => r.order_ref, "font-mono text-xs"),
    text(
      "serial_number",
      "Serial",
      (r) => r.serial_number,
      "font-mono text-xs"
    ),
    text("asset_tag", "Asset tag", (r) => r.asset_tag, "font-mono text-xs"),
    text("place", "Place", equipmentPlace),
  ]
}
