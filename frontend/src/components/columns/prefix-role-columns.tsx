import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { PrefixRole } from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { ColorBadge } from "@/components/cells/color-badge"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"
import { scopeColumn } from "@/components/local-catalog"

// The one source of truth for "a table of prefix roles": the name is the
// role's own pill, colour from its data.

export interface PrefixRoleColumnOpts<T extends PrefixRole = PrefixRole> {
  selection?: boolean
  /** Global / Local column - gate on `useMe().siteSeparation`. */
  scope?: boolean
  actions?: ActionsColumnOpts<T>
}

export function buildPrefixRoleColumns<T extends PrefixRole = PrefixRole>(
  opts: PrefixRoleColumnOpts<T> = {}
): ColumnDef<T, unknown>[] {
  const cols: ColumnDef<T, unknown>[] = []
  if (opts.selection) cols.push(selectionColumn<T>())
  cols.push({
    id: "name",
    accessorKey: "name",
    header: ({ column }) => <SortHeader column={column} label="Name" />,
    cell: ({ row }) => (
      <Link
        to="/prefix-roles/$id"
        params={{ id: row.original.id }}
        className="hover:opacity-90"
      >
        <ColorBadge
          name={row.original.name}
          color={row.original.color || undefined}
        />
      </Link>
    ),
    meta: { label: "Name" },
  })
  if (opts.scope) cols.push(scopeColumn<T>())
  cols.push(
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
    {
      id: "usage",
      accessorKey: "usage_count",
      header: ({ column }) => <SortHeader column={column} label="Prefixes" />,
      cell: ({ row }) => (
        <span className="num text-xs">{row.original.usage_count}</span>
      ),
      meta: { label: "Prefixes" },
    },
    {
      id: "weight",
      accessorKey: "weight",
      header: ({ column }) => <SortHeader column={column} label="Weight" />,
      cell: ({ row }) => (
        <span className="num text-xs">{row.original.weight}</span>
      ),
      meta: { label: "Weight" },
    },
    timeAgoColumn<T>({
      id: "updated",
      header: "Updated",
      get: (r) => r.updated_at,
      align: "right",
    })
  )
  if (opts.actions) cols.push(actionsColumn<T>(opts.actions))
  return cols
}
