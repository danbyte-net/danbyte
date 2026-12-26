import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { Delivery } from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { dash } from "@/components/cells/dash"
import { TimeCell, timeAgoColumn } from "@/components/cells/time-ago"
import { DateText } from "@/components/columns/support-contract-columns"
import {
  ArrivalBadge,
  contentsText,
  DELIVERY_STATES,
  DeliveryStateBadge,
} from "@/components/delivery-bits"
import { UserName } from "@/components/user-avatar"

// The one source of truth for "a table of deliveries"
// (docs/features/deliveries.md).

export type DeliveryColumnId =
  | "delivery"
  | "state"
  | "from"
  | "to"
  | "contents"
  | "expected_on"
  | "carrier"
  | "responsible"
  | "last_activity"
  | "updated"

const ORDER: DeliveryColumnId[] = [
  "delivery",
  "state",
  "from",
  "to",
  "contents",
  "expected_on",
  "carrier",
  "responsible",
  "last_activity",
  "updated",
]

export interface DeliveryColumnOpts {
  omit?: DeliveryColumnId[]
  selection?: boolean
}

export function buildDeliveryColumns(
  opts: DeliveryColumnOpts = {}
): ColumnDef<Delivery, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  const byId: Record<DeliveryColumnId, () => ColumnDef<Delivery, unknown>> = {
    delivery: () => ({
      id: "delivery",
      accessorFn: (d) => d.numid ?? 0,
      header: ({ column }) => <SortHeader column={column} label="Delivery" />,
      cell: ({ row }) => (
        <Link
          to="/deliveries/$id"
          params={{ id: row.original.id }}
          className="link font-medium whitespace-nowrap"
        >
          {row.original.display}
        </Link>
      ),
      meta: { export: { value: (d: Delivery) => d.display } },
    }),
    state: () => ({
      id: "state",
      accessorKey: "state",
      header: ({ column }) => <SortHeader column={column} label="State" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1">
          <DeliveryStateBadge
            state={row.original.state}
            declined={row.original.declined}
          />
          <ArrivalBadge arrival={row.original.arrival} />
        </span>
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "State",
          get: (d: Delivery) =>
            DELIVERY_STATES.find((s) => s.value === d.state)?.label ?? d.state,
        },
        export: { value: (d: Delivery) => d.state_label },
      },
    }),
    from: () => ({
      id: "from",
      accessorFn: (d) => d.from_name,
      header: ({ column }) => <SortHeader column={column} label="From" />,
      cell: ({ row }) => <SiteName site={row.original.origin} />,
    }),
    to: () => ({
      id: "to",
      accessorFn: (d) => d.to_name,
      header: ({ column }) => <SortHeader column={column} label="To" />,
      cell: ({ row }) => <SiteName site={row.original.destination} />,
    }),
    contents: () => ({
      id: "contents",
      accessorFn: (d) => d.counts.devices + d.counts.parts,
      header: ({ column }) => <SortHeader column={column} label="Contents" />,
      cell: ({ row }) => (
        <span className="text-xs whitespace-nowrap">
          {contentsText(row.original.counts.devices, row.original.counts.parts)}
        </span>
      ),
    }),
    expected_on: () => ({
      id: "expected_on",
      accessorFn: (d) => d.expected_on ?? "",
      header: ({ column }) => <SortHeader column={column} label="Expected" />,
      cell: ({ row }) => <DateText value={row.original.expected_on} />,
    }),
    carrier: () => ({
      id: "carrier",
      accessorKey: "carrier",
      header: ({ column }) => <SortHeader column={column} label="Carrier" />,
      cell: ({ row }) =>
        row.original.carrier ? (
          <span className="text-xs">{row.original.carrier}</span>
        ) : (
          dash
        ),
    }),
    responsible: () => ({
      id: "responsible",
      accessorFn: (d) => d.responsible?.display_name ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="Responsible" />
      ),
      cell: ({ row }) =>
        row.original.responsible ? (
          <UserName
            name={row.original.responsible.display_name}
            id={row.original.responsible.id}
            className="text-xs"
          />
        ) : (
          dash
        ),
    }),
    last_activity: () => ({
      id: "last_activity",
      accessorFn: (d) => d.last_activity?.at ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="Last activity" />
      ),
      cell: ({ row }) => {
        const last = row.original.last_activity
        return last ? (
          <span className="text-xs whitespace-nowrap">
            {last.label}
            {last.by && ` by ${last.by}`} <TimeCell iso={last.at} />
          </span>
        ) : (
          dash
        )
      },
      meta: {
        defaultHidden: true,
        export: {
          value: (d: Delivery) =>
            [d.last_activity?.label, d.last_activity?.by]
              .filter(Boolean)
              .join(" by "),
        },
      },
    }),
    updated: () => timeAgoColumn<Delivery>({ get: (d) => d.updated_at }),
  }
  const cols = ORDER.filter((id) => !omit.has(id)).map((id) => byId[id]())
  return opts.selection ? [selectionColumn<Delivery>(), ...cols] : cols
}

function SiteName({ site }: { site: Delivery["origin"] }) {
  if (!site) return dash
  if (!site.id) return <span className="text-xs">{site.name}</span>
  return (
    <Link
      to="/sites/$id"
      params={{ id: site.id }}
      className="link text-xs whitespace-nowrap"
    >
      {site.name}
    </Link>
  )
}
