import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { ChangeSet } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { proposerText } from "@/components/write-mode"
import { SortHeader } from "@/components/data-table"
import { dash } from "@/components/cells/dash"
import { timeAgoColumn } from "@/components/cells/time-ago"
import {
  ChangeSetStateBadge,
  changeCount,
  countsText,
} from "@/components/change-sets/parts"

// The one source of truth for "a table of change sets"
// (docs/features/change-sets.md).
export function buildChangeSetColumns(
  /** The list of what went live without approval: by whom, when and why. */
  without = false
): ColumnDef<ChangeSet, unknown>[] {
  const merged: ColumnDef<ChangeSet, unknown>[] = [
    {
      id: "merged_by",
      accessorFn: (r) => r.merged_by_username ?? "",
      header: ({ column }) => <SortHeader column={column} label="Merged by" />,
      cell: ({ row }) => row.original.merged_by_username ?? dash,
    },
    {
      id: "reason",
      accessorKey: "merge_reason",
      header: "Reason",
      cell: ({ row }) => row.original.merge_reason || dash,
    },
    timeAgoColumn<ChangeSet>({
      id: "merged_at",
      header: "Merged",
      get: (r) => r.merged_at,
    }),
  ]
  const columns: ColumnDef<ChangeSet, unknown>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <Link
          to="/change-sets/$id"
          params={{ id: row.original.id }}
          className="link font-medium whitespace-nowrap"
        >
          {row.original.name}
        </Link>
      ),
    },
    {
      id: "state",
      accessorKey: "state_label",
      header: ({ column }) => <SortHeader column={column} label="Status" />,
      cell: ({ row }) => <ChangeSetStateBadge set={row.original} />,
      meta: {
        facet: {
          kind: "enum",
          label: "Status",
          get: (r: ChangeSet) => r.state,
          formatValue: (_v: unknown, r: ChangeSet) => ({
            label: r.state_label,
          }),
        },
      },
    },
    {
      id: "changes",
      accessorFn: changeCount,
      header: ({ column }) => <SortHeader column={column} label="Changes" />,
      cell: ({ row }) => (
        <span className="num whitespace-nowrap text-muted-foreground">
          {countsText(row.original.counts)}
        </span>
      ),
    },
    {
      id: "author",
      accessorFn: (r) => r.proposer?.name ?? r.created_by_username ?? "",
      header: ({ column }) => <SortHeader column={column} label="Author" />,
      cell: ({ row }) => {
        const { created_by_username: by, proposer } = row.original
        if (!proposer) return by ?? dash
        return (
          <span className="flex min-w-0 items-center gap-1.5 whitespace-nowrap">
            <Badge variant="info">Proposed</Badge>
            <span className="truncate">by {proposerText(proposer)}</span>
          </span>
        )
      },
      meta: {
        facet: {
          kind: "enum",
          label: "Author",
          get: (r: ChangeSet) =>
            r.proposer?.name ?? r.created_by_username ?? "",
        },
      },
    },
    {
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) =>
        row.original.description ? (
          <span className="line-clamp-1 text-muted-foreground">
            {row.original.description}
          </span>
        ) : (
          dash
        ),
    },
    timeAgoColumn<ChangeSet>({ get: (r) => r.updated_at }),
  ]
  return without
    ? [
        ...columns.filter((c) =>
          ["name", "changes", "author"].includes(c.id ?? "")
        ),
        ...merged,
      ]
    : columns
}
