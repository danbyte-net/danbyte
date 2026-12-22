import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"

import { dash } from "@/components/cells/dash"
import { DeviceCell } from "@/components/cells/device-cell"
import { TimeCell } from "@/components/cells/time-ago"
import { MacLink } from "@/components/learned-macs-cell"
import { Badge } from "@/components/ui/badge"
import { TruncatedText } from "@/components/ui/truncated-text"
import type { Neighbor } from "@/lib/api"

/** What a reader is told about a neighbour that is a device out of their
 * sight (#581). */
export const HIDDEN_NEIGHBOR = "A device you can't view"

export interface NeighborColumnOpts {
  /** Which device it is - for lists that hold documented ones. */
  matched?: boolean
  actions?: (n: Neighbor) => React.ReactNode
}

/** The Neighbours list's columns. Server-paged, so nothing sorts. */
export function buildNeighborColumns({
  matched = false,
  actions,
}: NeighborColumnOpts = {}): ColumnDef<Neighbor>[] {
  const cols: ColumnDef<Neighbor>[] = [
    {
      id: "device",
      accessorFn: (n) => n.seen_by?.label ?? n.device.name,
      header: "Device",
      cell: ({ row: { original: n } }) =>
        n.seen_by ? (
          <span className="flex flex-col">
            <TruncatedText className="max-w-48">
              {n.seen_by.label}
            </TruncatedText>
            <span className="text-xs whitespace-nowrap text-muted-foreground">
              from <DeviceCell device={n.device} />
            </span>
          </span>
        ) : (
          <DeviceCell device={n.device} />
        ),
    },
    {
      id: "port",
      accessorFn: (n) => n.interface?.name ?? n.port_name,
      header: "Port",
      cell: ({ row: { original: n } }) =>
        n.interface ? (
          <Link
            to="/interfaces/$id"
            params={{ id: n.interface.id }}
            className="link font-mono text-xs whitespace-nowrap"
          >
            {n.interface.name}
          </Link>
        ) : (
          <span className="font-mono text-xs whitespace-nowrap">
            {n.port_name || "-"}
          </span>
        ),
    },
    {
      id: "neighbour",
      accessorFn: (n) => (n.state === "hidden" ? HIDDEN_NEIGHBOR : n.label),
      header: "Neighbour",
      cell: ({ row: { original: n } }) =>
        n.state === "hidden" ? (
          <span className="text-muted-foreground">{HIDDEN_NEIGHBOR}</span>
        ) : (
          <span className="flex min-w-0 items-center gap-2">
            <TruncatedText className="max-w-72 min-w-0 font-medium">
              {n.label}
            </TruncatedText>
            {n.state === "ambiguous" && (
              <Badge variant="warning">
                {n.candidates.length > 1
                  ? `${n.candidates.length} devices fit`
                  : "Several devices fit"}
              </Badge>
            )}
            {n.gone_at && <Badge variant="secondary">Gone</Badge>}
          </span>
        ),
    },
    {
      id: "kind",
      accessorFn: (n) => (n.state === "hidden" ? "" : n.kind_label),
      header: "Kind",
      cell: ({ row: { original: n } }) =>
        n.state === "hidden" ? (
          dash
        ) : (
          <span className="whitespace-nowrap">{n.kind_label}</span>
        ),
    },
    {
      id: "type",
      accessorFn: (n) =>
        n.state === "hidden" ? "" : n.platform || n.description,
      header: "Type",
      cell: ({ row: { original: n } }) => {
        const text =
          n.state === "hidden"
            ? ""
            : n.platform || n.description || n.vendor?.name
        return text ? (
          <TruncatedText className="block max-w-64 text-xs">
            {text}
          </TruncatedText>
        ) : (
          dash
        )
      },
    },
    {
      id: "address",
      accessorFn: (n) => (n.state === "hidden" ? "" : (n.address ?? "")),
      header: "Address",
      cell: ({ row: { original: n } }) =>
        n.state !== "hidden" && n.address ? (
          <span className="font-mono text-xs">{n.address}</span>
        ) : (
          dash
        ),
    },
    {
      id: "remote_port",
      meta: { defaultHidden: true },
      accessorFn: (n) => (n.state === "hidden" ? "" : n.remote_port),
      header: "Its port",
      cell: ({ row: { original: n } }) =>
        n.state !== "hidden" && n.remote_port ? (
          <TruncatedText className="block max-w-40 font-mono text-xs">
            {n.remote_port}
          </TruncatedText>
        ) : (
          dash
        ),
    },
  ]
  if (matched)
    cols.push({
      id: "matched",
      accessorFn: (n) =>
        n.state === "hidden" ? "" : (n.matched_device?.name ?? ""),
      header: "Documented as",
      cell: ({ row: { original: n } }) =>
        n.state === "hidden" ? dash : <DeviceCell device={n.matched_device} />,
    })
  cols.push({
    id: "last_seen",
    accessorFn: (n) => n.last_seen,
    header: "Last seen",
    cell: ({ row }) => <TimeCell iso={row.original.last_seen} />,
  })
  cols.push({
    id: "mac",
    meta: { defaultHidden: true },
    accessorFn: (n) => (n.state === "hidden" ? "" : n.mac),
    header: "MAC",
    cell: ({ row: { original: n } }) =>
      n.state !== "hidden" && n.mac ? <MacLink mac={n.mac} /> : dash,
  })
  if (actions)
    cols.push({
      id: "actions",
      header: "",
      cell: ({ row }) => actions(row.original),
    })
  return cols
}
