import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { NamedDashboard } from "@/lib/api"
import { dash } from "@/components/cells/dash"
import { TimeCell } from "@/components/cells/time-ago"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { Badge } from "@/components/ui/badge"
import { PersonLink } from "@/components/user-avatar"

const VISIBILITY: Record<NamedDashboard["visibility"], string> = {
  private: "Only me",
  tenant: "Tenant",
  groups: "Groups",
}

/** The checkbox column; a built-in dashboard has none, as it can't be
 * deleted. */
function bulkColumn(): ColumnDef<NamedDashboard> {
  const base = selectionColumn<NamedDashboard>()
  const cell = base.cell
  return {
    ...base,
    cell: (ctx) =>
      ctx.row.original.built_in || typeof cell !== "function"
        ? null
        : cell(ctx),
  }
}

/** A named dashboard, as a row of the dashboards list. `selection` adds
 * the leading checkbox column for bulk selection. */
export function dashboardColumns(
  opts: { selection?: boolean } = {}
): ColumnDef<NamedDashboard>[] {
  return [
    ...(opts.selection ? [bulkColumn()] : []),
    {
      id: "name",
      accessorFn: (r) => r.name,
      header: ({ column }) => <SortHeader column={column} label="Dashboard" />,
      cell: ({ row }) => (
        <Link
          to="/dashboards/$id"
          params={{ id: row.original.id }}
          className="link font-medium"
        >
          {row.original.name}
        </Link>
      ),
    },
    {
      id: "description",
      accessorFn: (r) => r.description,
      header: "Description",
      cell: ({ row }) => row.original.description || dash,
    },
    {
      id: "owner",
      accessorFn: (r) => r.owner_name,
      header: ({ column }) => <SortHeader column={column} label="Owner" />,
      cell: ({ row }) =>
        row.original.built_in ? (
          <Badge variant="outline">Built-in</Badge>
        ) : (
          <PersonLink
            name={row.original.owner_name}
            username={row.original.owner_name}
          />
        ),
      meta: {
        facet: {
          kind: "enum" as const,
          label: "Owner",
          get: (r: NamedDashboard) => (r.built_in ? "Built-in" : r.owner_name),
        },
      },
    },
    {
      id: "visibility",
      accessorFn: (r) => r.visibility,
      header: "Shared with",
      cell: ({ row }) =>
        row.original.built_in ? (
          dash
        ) : (
          <Badge variant="secondary">
            {VISIBILITY[row.original.visibility]}
          </Badge>
        ),
      meta: {
        facet: {
          kind: "enum" as const,
          label: "Shared with",
          get: (r: NamedDashboard) => (r.built_in ? null : r.visibility),
          formatValue: (v: string) => ({
            label: VISIBILITY[v as NamedDashboard["visibility"]],
          }),
        },
      },
    },
    {
      id: "widgets",
      accessorFn: (r) => ("items" in r.layout ? r.layout.items.length : 0),
      header: "Widgets",
      cell: ({ row }) => (
        <span className="num">
          {"items" in row.original.layout
            ? row.original.layout.items.length
            : 0}
        </span>
      ),
    },
    {
      id: "updated",
      accessorFn: (r) => r.updated_at,
      header: ({ column }) => <SortHeader column={column} label="Updated" />,
      cell: ({ row }) =>
        row.original.updated_at ? (
          <TimeCell iso={row.original.updated_at} />
        ) : (
          dash
        ),
    },
  ]
}
