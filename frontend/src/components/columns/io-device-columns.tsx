import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { IoDevice, IoProtocol } from "@/lib/api"
import { ioFieldLabels } from "@/lib/io-systems"
import { SortHeader } from "@/components/data-table"
import { StatusBadge } from "@/components/status-badge"
import { dash } from "@/components/cells/dash"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"

// The one source of truth for "an I/O system's devices" (#570): the I/O
// systems tab and the I/O system page build their rows here.

const hidden = <span className="text-xs text-muted-foreground">Hidden</span>

export function buildIoDeviceColumns({
  protocol,
  actions,
}: {
  protocol: IoProtocol
  actions?: ActionsColumnOpts<IoDevice>
}): ColumnDef<IoDevice>[] {
  const labels = ioFieldLabels(protocol)
  const number = protocol === "profibus" ? "Address" : "Number"
  const cols: ColumnDef<IoDevice>[] = [
    {
      id: "device_number",
      accessorFn: (r) => r.device_number ?? undefined,
      sortUndefined: "last",
      header: ({ column }) => <SortHeader column={column} label={number} />,
      cell: ({ row }) =>
        row.original.device_number != null ? (
          <span className="num text-xs">{row.original.device_number}</span>
        ) : (
          dash
        ),
    },
    {
      id: "device_name",
      accessorKey: "device_name",
      header: ({ column }) => (
        <SortHeader column={column} label={labels.name} />
      ),
      cell: ({ row }) =>
        row.original.device_name ? (
          <span className="font-mono text-xs whitespace-nowrap">
            {row.original.device_name}
          </span>
        ) : (
          dash
        ),
    },
    {
      id: "device",
      accessorFn: (r) => r.device?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Device" />,
      cell: ({ row }) =>
        row.original.device ? (
          <Link
            to="/devices/$id"
            params={{ id: row.original.device.id }}
            className="link font-medium whitespace-nowrap"
          >
            {row.original.device.name}
          </Link>
        ) : (
          hidden
        ),
    },
    {
      id: "type",
      accessorFn: (r) => r.device?.device_type?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) => {
        const type = row.original.device?.device_type
        return type ? (
          <Link
            to="/device-types/$id"
            params={{ id: type.id }}
            className="link text-xs whitespace-nowrap"
          >
            {type.name}
          </Link>
        ) : (
          dash
        )
      },
    },
    {
      id: "station",
      accessorFn: (r) => r.device?.station?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Station" />,
      cell: ({ row }) => {
        const station = row.original.device?.station
        return station ? (
          <Link
            to="/stations/$id"
            params={{ id: station.id }}
            className="link text-xs whitespace-nowrap"
          >
            {station.name}
          </Link>
        ) : (
          dash
        )
      },
    },
    {
      id: "status",
      accessorFn: (r) => r.device?.status?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Status" />,
      cell: ({ row }) =>
        row.original.device?.status ? (
          <StatusBadge status={row.original.device.status} />
        ) : (
          dash
        ),
    },
    {
      id: "primary_ip",
      accessorFn: (r) => r.device?.primary_ip?.ip_address ?? "",
      header: ({ column }) => <SortHeader column={column} label="Primary IP" />,
      cell: ({ row }) => {
        const ip = row.original.device?.primary_ip
        return ip ? (
          <Link
            to="/ips/$id"
            params={{ id: ip.id }}
            className="link font-mono text-xs"
          >
            {ip.ip_address}
          </Link>
        ) : (
          dash
        )
      },
    },
    {
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) =>
        row.original.description ? (
          <span className="text-xs text-muted-foreground">
            {row.original.description}
          </span>
        ) : (
          dash
        ),
    },
  ]
  if (actions) cols.push(actionsColumn<IoDevice>(actions))
  return cols
}
