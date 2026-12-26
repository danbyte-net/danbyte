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
import { PersonLink } from "@/components/user-avatar"
import { RiskBadge, usePlannedTime } from "@/components/change-sets/approvals"
import { RISKS } from "@/components/change-sets/plan"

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
      cell: ({ row }) =>
        row.original.merged_by_username ? (
          <PersonLink
            name={row.original.merged_by_username}
            username={row.original.merged_by_username}
          />
        ) : (
          dash
        ),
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
        if (!proposer) return by ? <PersonLink name={by} username={by} /> : dash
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

function PlannedTime({ set }: { set: ChangeSet }) {
  const time = usePlannedTime(set)
  return time ? <span className="whitespace-nowrap">{time}</span> : dash
}

/** What became of a set besides its status. */
function troubles(r: ChangeSet): { slug: string; name: string }[] {
  return [
    ...(r.sent_back ? [{ slug: "sent-back", name: "Sent back" }] : []),
    ...(r.unapproved ? [{ slug: "unapproved", name: "Without approval" }] : []),
  ]
}

/** The sets of one person, for whoever approves them: how they went, how
 * risky, where and when (docs/features/people-pages.md). */
export function buildPersonChangeSetColumns(
  /** By others: the sets this person approved. */
  withAuthor = false
): ColumnDef<ChangeSet, unknown>[] {
  const usual = Object.fromEntries(
    buildChangeSetColumns().map((c) => [c.id, c])
  )
  return [
    usual.name,
    usual.state,
    {
      id: "went",
      accessorFn: (r) => r.sent_back * 2 + Number(r.unapproved),
      header: ({ column }) => <SortHeader column={column} label="Approval" />,
      cell: ({ row }) => {
        const { sent_back: back, unapproved } = row.original
        if (!back && !unapproved) return dash
        return (
          <span className="flex gap-1.5 whitespace-nowrap">
            {back > 0 && (
              <Badge variant="warning">
                Sent back{back > 1 ? ` ${back} times` : ""}
              </Badge>
            )}
            {unapproved && (
              <Badge variant="destructive">Without approval</Badge>
            )}
          </span>
        )
      },
      meta: {
        facet: { kind: "tags", label: "Approval", get: troubles },
        export: {
          value: (r) =>
            troubles(r)
              .map((t) => t.name)
              .join(", "),
        },
      },
    },
    {
      id: "risk",
      accessorFn: (r) => ["", "low", "medium", "high"].indexOf(r.risk),
      header: ({ column }) => <SortHeader column={column} label="Risk" />,
      cell: ({ row }) =>
        row.original.risk ? <RiskBadge risk={row.original.risk} /> : dash,
      meta: {
        facet: {
          kind: "enum",
          label: "Risk",
          get: (r: ChangeSet) => r.risk || "none",
          formatValue: (v: string) => ({
            label: RISKS.find((r) => r.value === v)?.label ?? "Not said",
          }),
        },
        export: {
          value: (r) => RISKS.find((x) => x.value === r.risk)?.label ?? "",
        },
      },
    },
    ...(withAuthor ? [usual.author] : []),
    {
      id: "site",
      accessorFn: (r) => (r.sites ?? []).join(", "),
      header: ({ column }) => <SortHeader column={column} label="Sites" />,
      cell: ({ row }) => {
        const names = row.original.sites ?? []
        if (!names.length) return dash
        return (
          <span className="whitespace-nowrap">
            {names.slice(0, 2).join(", ")}
            {names.length > 2 && (
              <span className="text-muted-foreground">
                {" "}
                +{names.length - 2}
              </span>
            )}
          </span>
        )
      },
      meta: {
        facet: {
          kind: "tags",
          label: "Site",
          get: (r: ChangeSet) =>
            (r.sites ?? []).map((name) => ({ slug: name, name })),
        },
      },
    },
    {
      id: "planned",
      accessorFn: (r) => r.planned_from ?? "",
      header: ({ column }) => <SortHeader column={column} label="Planned" />,
      cell: ({ row }) => <PlannedTime set={row.original} />,
    },
    usual.changes,
    timeAgoColumn<ChangeSet>({ get: (r) => r.updated_at }),
  ]
}
