import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type {
  ServiceNowColumn,
  ServiceNowConnection,
  ServiceNowTableCheck,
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
import { SyncStatusBadge } from "@/components/integrations/sync-status-badge"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"

// The ServiceNow tables: connections (/servicenow), what the last test could
// read, and the columns of one ServiceNow table (both on /servicenow/$id).

type BadgeVariant = "success" | "warning" | "destructive" | "secondary"

const SYNC_MODE = {
  review: "Review",
  auto: "Automatic",
  manual: "Manual",
} as const

/** A badge, with its reason in the tooltip when there is one. */
function ReasonBadge({
  variant,
  label,
  reason,
}: {
  variant: BadgeVariant
  label: string
  reason?: string
}) {
  const badge = (
    <Badge variant={variant} className="text-[10px]">
      {label}
    </Badge>
  )
  if (!reason) return badge
  return (
    <Tooltip>
      <TooltipTrigger asChild>{badge}</TooltipTrigger>
      <TooltipContent variant="panel" className="max-w-96">
        {reason}
      </TooltipContent>
    </Tooltip>
  )
}

export function ServiceNowTestBadge({
  conn,
}: {
  conn: Pick<ServiceNowConnection, "last_test_status" | "last_test_error">
}) {
  switch (conn.last_test_status) {
    case "ok":
      return <ReasonBadge variant="success" label="OK" />
    case "partial":
      return <ReasonBadge variant="warning" label="Partial access" />
    case "failed":
      return (
        <ReasonBadge
          variant="destructive"
          label="Failed"
          reason={conn.last_test_error}
        />
      )
    default:
      return <ReasonBadge variant="secondary" label="Not tested" />
  }
}

export function TableAccessBadge({ check }: { check: ServiceNowTableCheck }) {
  if (check.status === "readable")
    return check.partial ? (
      <ReasonBadge
        variant="warning"
        label="Partly readable"
        reason="ServiceNow holds some of the counted rows back from this account."
      />
    ) : (
      <ReasonBadge variant="success" label="Readable" />
    )
  return (
    <ReasonBadge
      variant={check.status === "not_allowed" ? "destructive" : "secondary"}
      label={check.status === "not_allowed" ? "Not allowed" : "Not found"}
      reason={check.detail}
    />
  )
}

export function buildServiceNowConnectionColumns<
  T extends ServiceNowConnection = ServiceNowConnection,
>(opts: { actions?: ActionsColumnOpts<T> } = {}): ColumnDef<T, unknown>[] {
  const cols: ColumnDef<T, unknown>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="flex items-center gap-2 font-medium">
          <Link
            to="/servicenow/$id"
            params={{ id: row.original.id }}
            className="link"
          >
            {row.original.name}
          </Link>
          {!row.original.enabled && (
            <Badge variant="secondary" className="text-[10px]">
              Disabled
            </Badge>
          )}
        </span>
      ),
    },
    {
      id: "instance",
      accessorKey: "instance",
      header: ({ column }) => <SortHeader column={column} label="Instance" />,
      cell: ({ row }) => (
        <span className="font-mono text-[11px] text-muted-foreground">
          {row.original.instance}
        </span>
      ),
    },
    {
      id: "auth_kind",
      accessorKey: "auth_kind_display",
      header: "Sign-in",
      cell: ({ row }) => (
        <Badge variant="outline" className="text-[10px]">
          {row.original.auth_kind === "oauth" ? "OAuth" : "Basic"}
        </Badge>
      ),
    },
    {
      id: "last_test",
      accessorKey: "last_test_status",
      header: "Last test",
      cell: ({ row }) => (
        <span className="flex items-center gap-2">
          <ServiceNowTestBadge conn={row.original} />
          {row.original.last_test_at && (
            <TimeCell iso={row.original.last_test_at} />
          )}
        </span>
      ),
    },
    {
      id: "setup",
      accessorFn: (c) => (c.setup_at ? SYNC_MODE[c.sync_mode] : "Not set up"),
      header: "Import",
      cell: ({ row }) =>
        row.original.setup_at ? (
          <Badge variant="outline" className="text-[10px]">
            {SYNC_MODE[row.original.sync_mode]}
          </Badge>
        ) : (
          <Badge variant="secondary" className="text-[10px]">
            Not set up
          </Badge>
        ),
    },
    {
      id: "last_sync",
      accessorFn: (c) => c.last_sync_at ?? "",
      header: ({ column }) => <SortHeader column={column} label="Last sync" />,
      cell: ({ row }) =>
        row.original.setup_at ? (
          <span className="flex items-center gap-2">
            <SyncStatusBadge
              status={row.original.last_sync_status}
              error={row.original.last_sync_error}
              skipped={row.original.last_sync_skipped}
            />
            {row.original.last_sync_at && (
              <TimeCell iso={row.original.last_sync_at} />
            )}
          </span>
        ) : (
          dash
        ),
    },
    {
      id: "open_review",
      accessorFn: (c) => c.open_review ?? 0,
      header: ({ column }) => <SortHeader column={column} label="Review" />,
      cell: ({ row }) => {
        const n = row.original.open_review
        if (!n) return dash
        return (
          <Link
            to="/servicenow/$id"
            params={{ id: row.original.id }}
            search={{ tab: "review" }}
          >
            <Badge variant="warning" className="num text-[10px]">
              {n}
            </Badge>
          </Link>
        )
      },
    },
  ]
  if (opts.actions) cols.push(actionsColumn<T>(opts.actions))
  return cols
}

export function buildServiceNowTableColumns(): ColumnDef<
  ServiceNowTableCheck,
  unknown
>[] {
  return [
    {
      id: "label",
      accessorKey: "label",
      header: "Data",
      cell: ({ row }) => (
        <span className="font-medium">{row.original.label}</span>
      ),
    },
    {
      id: "table",
      accessorKey: "table",
      header: "Table",
      cell: ({ row }) => (
        <span className="font-mono text-[11px] text-muted-foreground">
          {row.original.table}
        </span>
      ),
    },
    {
      id: "status",
      accessorKey: "status",
      header: "Access",
      cell: ({ row }) => <TableAccessBadge check={row.original} />,
    },
    {
      id: "rows",
      accessorKey: "rows",
      header: "Rows",
      cell: ({ row }) =>
        row.original.status !== "readable" || row.original.rows === null ? (
          dash
        ) : (
          <span className="num">{row.original.rows.toLocaleString()}</span>
        ),
    },
  ]
}

export function buildServiceNowFieldColumns(): ColumnDef<
  ServiceNowColumn,
  unknown
>[] {
  return [
    {
      id: "label",
      accessorKey: "label",
      header: ({ column }) => <SortHeader column={column} label="Label" />,
      cell: ({ row }) => (
        <span className="font-medium">{row.original.label}</span>
      ),
    },
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Column" />,
      cell: ({ row }) => (
        <span className="font-mono text-[11px] text-muted-foreground">
          {row.original.name}
        </span>
      ),
    },
    {
      id: "type",
      accessorFn: (c) => c.type || "Type unknown",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) => {
        const { type, reference } = row.original
        if (!type)
          return (
            <Badge variant="secondary" className="text-[10px]">
              Type unknown
            </Badge>
          )
        return (
          <span className="flex items-center gap-2">
            <Badge variant="outline" className="text-[10px]">
              {type}
            </Badge>
            {reference && (
              <span className="font-mono text-[11px] text-muted-foreground">
                {reference}
              </span>
            )}
          </span>
        )
      },
    },
    {
      id: "choices",
      accessorFn: (c) => c.choices.map((x) => x.label).join(", "),
      header: "Choices",
      cell: ({ row }) => {
        const { choices } = row.original
        if (choices.length === 0) return dash
        return (
          <Tooltip>
            <TooltipTrigger asChild>
              <Badge variant="outline" className="num text-[10px]">
                {choices.length}
              </Badge>
            </TooltipTrigger>
            <TooltipContent variant="panel" className="max-w-96">
              {choices
                .slice(0, 12)
                .map((c) => c.label || c.value)
                .join(", ")}
              {choices.length > 12 && ` … ${choices.length - 12} more`}
            </TooltipContent>
          </Tooltip>
        )
      },
    },
    {
      id: "samples",
      accessorFn: (c) => c.samples.join(", "),
      header: "Samples",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.samples.length === 0 ? (
          dash
        ) : (
          <span className="text-xs text-muted-foreground">
            {row.original.samples.join(" · ")}
          </span>
        ),
    },
  ]
}
