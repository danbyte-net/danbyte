import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { CheckStatus, MonitoredAddress } from "@/lib/api"
import { TimeCell } from "@/components/cells/time-ago"
import { SortHeader } from "@/components/data-table"
import { TruncatedText } from "@/components/ui/truncated-text"
import { cn } from "@/lib/utils"
import { CheckBadges } from "@/components/monitoring/check-badges"
import { AddressStateBadge } from "@/components/monitoring/address-state"
import { ExternalChips } from "@/components/monitoring/external-chips"
import { ExternalStatusHover } from "@/components/monitoring/external-status"
import { StatusStrip } from "@/components/monitoring/status-strip"

type Column = ColumnDef<MonitoredAddress>
export type MonitoredAddressColumn =
  | "status"
  | "ip"
  | "name"
  | "device"
  | "checks"
  | "strip"
  | "latency"
  | "since"
  | "last_checked"

/** As wide as the table can give (lib/fit-table.ts); the whole name shows when
 * pointed at. */
const NARROW = "block max-w-(--fit-name,18rem)"

const header =
  (label: string): Column["header"] =>
  ({ column }) => <SortHeader column={column} label={label} />

/** An address with what its checks say, for the Monitoring tabs. */
export function monitoredAddressColumns({
  strip,
  omit = [],
}: {
  /** The window the segments were cut to. */
  strip: { since: string; until: string } | null
  omit?: MonitoredAddressColumn[]
}): Column[] {
  const all: Column[] = [
    {
      id: "status",
      accessorFn: (r) => r.status,
      header: header("Status"),
      cell: ({ row: { original: r } }) => {
        const entry = {
          ...r,
          status: isCheckState(r.status) ? r.status : null,
          counts: stateCounts(r),
          checks: r.checks.length,
        }
        const badge = <AddressStateBadge state={r.status} />
        return (
          <span className="inline-flex items-center gap-1.5">
            {r.checks.length > 0 && !r.excluded ? (
              <ExternalStatusHover entry={entry}>{badge}</ExternalStatusHover>
            ) : (
              badge
            )}
            <ExternalChips entry={entry} />
          </span>
        )
      },
    },
    {
      id: "ip",
      accessorFn: (r) => r.ip_address,
      header: header("Address"),
      cell: ({ row: { original: r } }) => (
        <Link
          to="/ips/$id"
          params={{ id: r.id }}
          search={{ tab: "monitoring" }}
          className="link font-mono font-medium"
        >
          {r.ip_address}
        </Link>
      ),
    },
    {
      id: "name",
      accessorFn: (r) => r.dns_name || r.description,
      header: header("Name"),
      cell: ({ row: { original: r } }) =>
        (r.dns_name || r.description) && (
          <TruncatedText
            className={cn(NARROW, !r.dns_name && "text-muted-foreground")}
          >
            {r.dns_name || r.description}
          </TruncatedText>
        ),
    },
    {
      id: "device",
      accessorFn: (r) => r.device?.name ?? r.virtual_machine?.name ?? "",
      header: header("Device"),
      cell: ({ row: { original: r } }) =>
        r.device ? (
          <Link
            to="/devices/$id"
            params={{ id: r.device.id }}
            search={{ tab: "monitoring" }}
            className="link"
          >
            <TruncatedText className={NARROW}>{r.device.name}</TruncatedText>
          </Link>
        ) : r.virtual_machine ? (
          <Link
            to="/virtual-machines/$id"
            params={{ id: r.virtual_machine.id }}
            search={{ tab: "monitoring" }}
            className="link"
          >
            <TruncatedText className={NARROW}>
              {r.virtual_machine.name}
            </TruncatedText>
          </Link>
        ) : null,
    },
    {
      id: "since",
      accessorFn: (r) => r.since ?? "",
      header: header("Since"),
      cell: ({ row: { original: r } }) =>
        r.since ? <TimeCell iso={r.since} /> : null,
    },
    {
      id: "checks",
      accessorFn: (r) => r.checks.map((c) => c.template.name).join(", "),
      enableSorting: false,
      header: "Checks",
      cell: ({ row: { original: r } }) =>
        r.checks.length === 0 ? null : (
          <CheckBadges checks={r.checks} excluded={r.excluded} />
        ),
    },
    {
      id: "strip",
      enableSorting: false,
      header: "7 days",
      cell: ({ row: { original: r } }) =>
        strip && r.segments.length > 0 ? (
          <span className="block w-full min-w-12">
            <StatusStrip
              segments={r.segments}
              since={strip.since}
              until={strip.until}
              scope={{ ip: r.id }}
              quiet
            />
          </span>
        ) : null,
    },
    {
      id: "latency",
      accessorFn: (r) => r.last_latency_ms ?? -1,
      header: header("Latency"),
      cell: ({ row: { original: r } }) =>
        r.last_latency_ms == null ? null : (
          <span className="num text-xs text-muted-foreground">
            {r.last_latency_ms.toFixed(1)} ms
          </span>
        ),
    },
    {
      id: "last_checked",
      accessorFn: (r) => r.last_checked ?? "",
      header: header("Last checked"),
      cell: ({ row: { original: r } }) =>
        r.last_checked ? <TimeCell iso={r.last_checked} /> : null,
    },
  ]
  return all.filter((c) => !omit.includes(c.id as MonitoredAddressColumn))
}

const isCheckState = (s: MonitoredAddress["status"]): s is CheckStatus =>
  s !== "excluded" && s !== "not_monitored" && s !== "flapping"

function stateCounts(r: MonitoredAddress) {
  const out: Partial<Record<CheckStatus, number>> = {}
  for (const c of r.checks) out[c.status] = (out[c.status] ?? 0) + 1
  return out
}
