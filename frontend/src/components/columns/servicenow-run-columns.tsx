import type { ColumnDef } from "@tanstack/react-table"

import type {
  ServiceNowMade,
  ServiceNowRun,
  ServiceNowRunState,
} from "@/lib/api"
import { SortHeader } from "@/components/data-table"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { dash } from "@/components/cells/dash"
import { TimeCell } from "@/components/cells/time-ago"

// The ServiceNow connection's Runs tab: one row per run.

const STATE: Record<
  ServiceNowRunState,
  { label: string; variant: "success" | "destructive" | "secondary" | "info" }
> = {
  running: { label: "Running", variant: "info" },
  ok: { label: "OK", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  stopped: { label: "Stopped", variant: "secondary" },
}

/** A run's state, with its error in the tooltip when there is one. */
export function ServiceNowRunBadge({
  state,
  error,
}: {
  state: ServiceNowRunState
  error?: string
}) {
  const badge = (
    <Badge variant={STATE[state].variant} className="text-[10px]">
      {STATE[state].label}
    </Badge>
  )
  if (!error) return badge
  return (
    <Tooltip>
      <TooltipTrigger asChild>{badge}</TooltipTrigger>
      <TooltipContent variant="panel" className="max-w-96">
        {error}
      </TooltipContent>
    </Tooltip>
  )
}

function ListBadge({
  label,
  items,
  variant = "outline",
}: {
  label: string
  items: string[]
  variant?: "outline" | "warning"
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant={variant} className="text-[10px] whitespace-nowrap">
          {label}
        </Badge>
      </TooltipTrigger>
      <TooltipContent variant="panel" className="max-w-96">
        <span className="whitespace-pre-wrap">
          {items.slice(0, 15).join("\n")}
          {items.length > 15 && `\n… ${items.length - 15} more`}
        </span>
      </TooltipContent>
    </Tooltip>
  )
}

const MADE: [keyof ServiceNowRun["made"], string, string][] = [
  ["sites", "site", "sites"],
  ["custom_fields", "field", "fields"],
  ["tags", "tag", "tags"],
]

function count(n: number) {
  return n ? <span className="num">{n.toLocaleString()}</span> : dash
}

export function buildServiceNowRunColumns(): ColumnDef<
  ServiceNowRun,
  unknown
>[] {
  return [
    {
      id: "started_at",
      accessorKey: "started_at",
      header: ({ column }) => <SortHeader column={column} label="Started" />,
      cell: ({ row }) => <TimeCell iso={row.original.started_at} />,
    },
    {
      id: "state",
      accessorFn: (r) => STATE[r.state].label,
      header: ({ column }) => <SortHeader column={column} label="State" />,
      cell: ({ row }) => (
        <ServiceNowRunBadge
          state={row.original.state}
          error={row.original.error}
        />
      ),
    },
    {
      id: "full",
      accessorFn: (r) => (r.full ? "Full" : "Changes"),
      header: "Read",
      cell: ({ row }) => (
        <span className="text-xs text-muted-foreground">
          {row.original.full ? "Full" : "Changes"}
        </span>
      ),
    },
    {
      id: "created",
      accessorFn: (r) => r.counts.created,
      header: ({ column }) => <SortHeader column={column} label="Created" />,
      cell: ({ row }) => count(row.original.counts.created),
    },
    {
      id: "updated",
      accessorFn: (r) => r.counts.updated,
      header: ({ column }) => <SortHeader column={column} label="Updated" />,
      cell: ({ row }) => count(row.original.counts.updated),
    },
    {
      id: "skipped",
      accessorFn: (r) => r.counts.skipped,
      header: ({ column }) => <SortHeader column={column} label="Skipped" />,
      cell: ({ row }) => count(row.original.counts.skipped),
    },
    {
      id: "waiting",
      accessorFn: (r) => r.counts.waiting,
      header: ({ column }) => <SortHeader column={column} label="In review" />,
      cell: ({ row }) => count(row.original.counts.waiting),
    },
    {
      id: "made",
      header: "Made",
      enableSorting: false,
      cell: ({ row }) => {
        const hidden = (k: keyof ServiceNowRun["made"]) =>
          row.original.made_hidden?.[k] ?? 0
        const parts = MADE.filter(
          ([k]) => row.original.made[k].length + hidden(k)
        ).map(([k, one, many]) => {
          const items: ServiceNowMade[] = row.original.made[k]
          const n = items.length + hidden(k)
          const names = items.map((m) => m.name)
          if (hidden(k)) names.push(`and ${hidden(k)} more you can't see`)
          return (
            <ListBadge
              key={k}
              label={`${n} ${n === 1 ? one : many}`}
              items={names}
            />
          )
        })
        return parts.length ? (
          <span className="flex items-center gap-1.5">{parts}</span>
        ) : (
          dash
        )
      },
    },
    {
      id: "unmatched",
      accessorFn: (r) => r.unmatched_count,
      header: ({ column }) => (
        <SortHeader column={column} label="Could not match" />
      ),
      cell: ({ row }) => {
        const r = row.original
        if (!r.unmatched_count) return dash
        if (r.unmatched.length === 0) return count(r.unmatched_count)
        return (
          <ListBadge
            variant="warning"
            label={`${r.unmatched_count}`}
            items={r.unmatched.map((u) =>
              u.reason ? `${u.name}: ${u.reason}` : u.name
            )}
          />
        )
      },
    },
  ]
}
