import { Fragment } from "react"
import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { Service } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { AddressStateBadge } from "@/components/monitoring/address-state"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { PlannedChangeMarker } from "@/components/planning/planned-change-badge"
import { dash } from "@/components/cells/dash"
import { numidColumn } from "@/components/cells/numid"
import { TimeCell, timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"

// The one source of truth for "a table of services". Every surface that lists
// services - /services, the device / VM Services pane - builds its columns here
// so a service row reads identically everywhere. Page-specific columns (the
// pane's Monitor toggle + dialog editor) are spliced around this factory's
// output; the shared cells are never re-authored inline.
//
// Facet meta (useTableFilters) is attached where it makes sense; panes that
// don't render a facet rail simply ignore it.

/** "TCP 443, 8443" - protocol uppercase + comma-joined ports. */
function formatProtocolPorts(svc: Service): string {
  return `${svc.protocol.toUpperCase()} ${svc.ports.join(", ")}`
}

/** The worst of its ports; each port, since when and how fast on hover. */
function ServiceState({
  state,
}: {
  state: NonNullable<Service["check_state"]>
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="inline-flex">
          <AddressStateBadge state={state.status} />
        </span>
      </TooltipTrigger>
      <TooltipContent variant="panel">
        <div className="grid grid-cols-[auto_auto_1fr] items-center gap-x-3 gap-y-1">
          {state.ports.map((p) => (
            <Fragment key={`${p.protocol}/${p.port}`}>
              <span className="font-mono text-xs">
                {p.protocol}/{p.port}
              </span>
              <AddressStateBadge state={p.status} />
              <span className="flex items-center gap-2 text-xs text-muted-foreground">
                {p.since && (
                  <span>
                    since <TimeCell iso={p.since} />
                  </span>
                )}
                {p.latency_ms != null && (
                  <span>{p.latency_ms.toFixed(1)} ms</span>
                )}
              </span>
            </Fragment>
          ))}
        </div>
      </TooltipContent>
    </Tooltip>
  )
}

/** What answers on a service, linked to the Software tab of its host. */
export function ServiceSoftware({ service }: { service: Service }) {
  if (service.software.length === 0) return dash
  const text = service.software
    .map((i) => [i.name, i.version].filter(Boolean).join(" "))
    .join(", ")
  if (service.device)
    return (
      <Link
        to="/devices/$id"
        params={{ id: service.device.id }}
        search={{ tab: "software" }}
        className="link whitespace-nowrap"
      >
        {text}
      </Link>
    )
  if (service.virtual_machine)
    return (
      <Link
        to="/virtual-machines/$id"
        params={{ id: service.virtual_machine.id }}
        search={{ tab: "software" }}
        className="link whitespace-nowrap"
      >
        {text}
      </Link>
    )
  return <span className="whitespace-nowrap">{text}</span>
}

/** When a scan last saw the port open; a badge once it was closed. */
export function ServiceSeen({ seen }: { seen: Service["seen"] }) {
  if (!seen.last_seen) return dash
  if (!seen.closed) return <TimeCell iso={seen.last_seen} />
  return (
    <Badge variant="warning" className="gap-1 whitespace-nowrap">
      Not seen since <TimeCell iso={seen.last_seen} />
    </Badge>
  )
}

export type ServiceColumnId =
  | "numid"
  | "name"
  | "ports"
  | "parent"
  | "ip"
  | "software"
  | "monitored"
  | "source"
  | "last_seen"
  | "description"
  | "updated"

const CANONICAL_ORDER: ServiceColumnId[] = [
  "numid",
  "name",
  "ports",
  "parent",
  "ip",
  "software",
  "monitored",
  "source",
  "last_seen",
  "description",
  "updated",
]

export interface ServiceColumnOpts<T extends Service = Service> {
  /** Drop columns. */
  omit?: ServiceColumnId[]
  /** Keep only these columns (canonical order still applies). */
  include?: ServiceColumnId[]
  /** Leading checkbox column for bulk selection. */
  selection?: boolean
  /** Leading "#" numid column - gate on `useMe().humanIds`. */
  humanIds?: boolean
  /** Link the name and IP to their detail pages. Default true; the pane on a
   * device / VM renders them as plain text - the row's own edit dialog is the
   * way in from there. */
  linked?: boolean
  /** Trailing RowActions column. */
  actions?: ActionsColumnOpts<T>
}

export function buildServiceColumns<T extends Service = Service>(
  opts: ServiceColumnOpts<T> = {}
): ColumnDef<T, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  // The "#" column only exists where the deployment enables human ids.
  if (!opts.humanIds) omit.add("numid")
  const keep = (id: ServiceColumnId) =>
    !omit.has(id) && (!opts.include || opts.include.includes(id))
  const linked = opts.linked ?? true

  const byId: Record<ServiceColumnId, () => ColumnDef<T, unknown>> = {
    numid: () => numidColumn<T>({ get: (r) => r.numid }),
    name: () => ({
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5">
          {linked ? (
            <Link
              to="/services/$id"
              params={{ id: row.original.id }}
              className="link font-medium"
            >
              {row.original.name}
            </Link>
          ) : (
            <span className="font-medium">{row.original.name}</span>
          )}
          <PlannedChangeMarker
            objectType="api.service"
            objectId={row.original.id}
          />
        </span>
      ),
    }),
    ports: () => ({
      id: "ports",
      header: "Protocol / Ports",
      cell: ({ row }) => (
        <span className="font-mono text-xs">
          {formatProtocolPorts(row.original)}
        </span>
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "Protocol",
          get: (r: T) => r.protocol_display,
        },
      },
    }),
    parent: () => ({
      id: "parent",
      header: ({ column }) => <SortHeader column={column} label="Parent" />,
      accessorFn: (r) => r.device?.name ?? r.virtual_machine?.name ?? "",
      cell: ({ row }) => {
        const s = row.original
        if (s.device)
          return (
            <Link
              to="/devices/$id"
              params={{ id: s.device.id }}
              className="link text-xs"
            >
              {s.device.name}
            </Link>
          )
        if (s.virtual_machine)
          return (
            <Link
              to="/virtual-machines/$id"
              params={{ id: s.virtual_machine.id }}
              className="link text-xs"
            >
              {s.virtual_machine.name}
            </Link>
          )
        return dash
      },
    }),
    ip: () => ({
      id: "ip",
      header: "IP",
      cell: ({ row }) => {
        const ip = row.original.ip_address
        if (!ip) return dash
        return linked ? (
          <Link
            to="/ips/$id"
            params={{ id: ip.id }}
            className="link font-mono text-xs"
          >
            {ip.ip_address}
          </Link>
        ) : (
          <span className="font-mono text-xs">{ip.ip_address}</span>
        )
      },
    }),
    monitored: () => ({
      id: "monitored",
      header: "Monitoring",
      cell: ({ row }) => {
        const svc = row.original
        if (!svc.monitored)
          return <span className="text-muted-foreground">Off</span>
        if (svc.check_state) return <ServiceState state={svc.check_state} />
        return svc.check_count > 0 ? (
          <Badge variant="success" title={`${svc.check_count} port check(s)`}>
            Monitored
          </Badge>
        ) : (
          <Badge
            variant="warning"
            title="Monitored, but no target IP yet - set an IP on the service or a primary IP on its device/VM."
          >
            No IP
          </Badge>
        )
      },
    }),
    software: () => ({
      id: "software",
      accessorFn: (r) => r.software.map((i) => i.name).join(", "),
      header: ({ column }) => <SortHeader column={column} label="Software" />,
      cell: ({ row }) => <ServiceSoftware service={row.original} />,
      meta: { label: "Software" },
    }),
    source: () => ({
      id: "source",
      accessorFn: (r) => r.seen.source,
      header: ({ column }) => <SortHeader column={column} label="Source" />,
      cell: ({ row }) => (
        <Badge variant="secondary">
          {row.original.seen.source === "discovery" ? "Discovery" : "Manual"}
        </Badge>
      ),
      meta: {
        label: "Source",
        facet: {
          kind: "enum",
          label: "Source",
          get: (r: T) => r.seen.source,
          formatValue: (v) => ({
            label: v === "discovery" ? "Discovery" : "Manual",
          }),
        },
      },
    }),
    last_seen: () => ({
      id: "last_seen",
      accessorFn: (r) => r.seen.last_seen ?? "",
      header: ({ column }) => <SortHeader column={column} label="Last seen" />,
      cell: ({ row }) => <ServiceSeen seen={row.original.seen} />,
      meta: { label: "Last seen" },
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
