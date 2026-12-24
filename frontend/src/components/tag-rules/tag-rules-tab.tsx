import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { UseQueryResult } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"

import type { Paginated, TagRule } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { versionText } from "@/lib/filter-expr"
import { useMe } from "@/lib/use-me"
import { TagBadge } from "@/components/cells/tag-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import {
  OBJECT_TYPE_LABEL,
  exprSummary,
} from "@/components/compliance/compliance-shared"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

import { DeleteTagRule } from "./delete-tag-rule"

export function useTagRules() {
  const { canDo } = useMe()
  return useQuery({
    queryKey: ["tag-rules"],
    queryFn: () => apiAll<TagRule>("/api/tag-rules/"),
    enabled: canDo("tag", "view"),
  })
}

/** A rule's state in one badge: off, standing still, or fine. */
export function TagRuleState({ rule }: { rule: TagRule }) {
  if (!rule.enabled) return <Badge variant="outline">Off</Badge>
  if (rule.error) return <Badge variant="destructive">Stopped</Badge>
  if (!rule.checked_at) return <Badge variant="outline">Checking…</Badge>
  return <Badge variant="success">On</Badge>
}

/** The tags a rule sets, each step with its versions. */
export function TagRuleSteps({ rule }: { rule: TagRule }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {rule.steps.map((s) => (
        <span key={s.id} className="inline-flex items-center gap-1">
          {s.version && (
            <span className="text-[12px] whitespace-nowrap text-muted-foreground">
              {versionText(s.version)}
            </span>
          )}
          {s.tags.map((t) => (
            <TagBadge key={t.id} tag={t} byRule />
          ))}
        </span>
      ))}
    </div>
  )
}

/** `/tags?tab=automatic`: the rules that set tags. */
export function TagRulesTab({
  query,
}: {
  query: UseQueryResult<Paginated<TagRule>>
}) {
  const { canDo } = useMe()
  const canEdit = canDo("tag", "change")
  const [deleting, setDeleting] = useState<TagRule | null>(null)
  const [find, setFind] = useState("")
  const rows = useMemo(() => {
    const q = find.trim().toLowerCase()
    return (query.data?.results ?? []).filter(
      (r) =>
        !q ||
        r.name.toLowerCase().includes(q) ||
        r.steps.some((s) =>
          s.tags.some((t) => t.name.toLowerCase().includes(q))
        )
    )
  }, [query.data, find])
  const columns = useMemo<ColumnDef<TagRule>[]>(
    () => [
      {
        id: "name",
        accessorKey: "name",
        header: ({ column }) => <SortHeader column={column} label="Rule" />,
        cell: ({ row }) => (
          <Link
            to="/tag-rules/$id"
            params={{ id: row.original.id }}
            className="link"
          >
            {row.original.name}
          </Link>
        ),
      },
      {
        id: "state",
        accessorFn: (r) => (!r.enabled ? 2 : r.error ? 0 : 1),
        header: ({ column }) => <SortHeader column={column} label="State" />,
        cell: ({ row }) => <TagRuleState rule={row.original} />,
      },
      {
        id: "tags",
        accessorFn: (r) =>
          r.steps.flatMap((s) => s.tags.map((t) => t.name)).join(", "),
        header: "Tags",
        cell: ({ row }) => <TagRuleSteps rule={row.original} />,
      },
      {
        id: "hosts",
        accessorKey: "hosts",
        header: ({ column }) => <SortHeader column={column} label="Hosts" />,
        cell: ({ row }) => (
          <Link
            to="/tag-rules/$id"
            params={{ id: row.original.id }}
            search={{ tab: "hosts" } as never}
            className="link num"
          >
            {row.original.hosts.toLocaleString()}
          </Link>
        ),
      },
      {
        id: "condition",
        accessorFn: (r) => exprSummary(r.condition, r.refs),
        header: "Where",
        cell: ({ row }) => (
          <span className="text-[12px] text-muted-foreground">
            {exprSummary(row.original.condition, row.original.refs)}
          </span>
        ),
      },
      {
        id: "applies",
        accessorFn: (r) =>
          r.object_types.map((t) => OBJECT_TYPE_LABEL[t] ?? t).join(", "),
        header: "Applies to",
        cell: ({ getValue }) => (
          <span className="text-muted-foreground">{getValue<string>()}</span>
        ),
      },
      {
        id: "checked",
        accessorKey: "checked_at",
        header: ({ column }) => <SortHeader column={column} label="Checked" />,
        cell: ({ row }) =>
          row.original.checked_at ? (
            <TimeCell iso={row.original.checked_at} />
          ) : (
            <span className="text-muted-foreground">-</span>
          ),
      },
      actionsColumn<TagRule>({
        editTo: "/tag-rules/$id/edit",
        editParams: (r) => ({ id: r.id }),
        canEdit: () => canEdit,
        onDelete: setDeleting,
        canDelete: () => canEdit,
      }),
    ],
    [canEdit]
  )
  return (
    <ListPageShell
      title="Automatic tags"
      embedded
      search={{
        value: find,
        onChange: setFind,
        placeholder: "Filter by name or tag…",
      }}
      add={
        canEdit && (
          <Button size="sm" asChild>
            <Link to="/tag-rules/new">Add rule</Link>
          </Button>
        )
      }
      actions={
        <Button size="sm" variant="outline" asChild>
          <Link to="/tag-rules/ready-made">Ready-made rules</Link>
        </Button>
      }
      query={query}
    >
      {query.data?.count === 0 ? (
        <EmptyState title="No automatic tags yet.">
          A rule tags devices and virtual machines by what is on them, such as
          TeamViewer. Add one, or pick from the ready-made rules.
        </EmptyState>
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          flexColumn="condition"
          tableId="tag-rules"
          exportName="tag-rules"
          exportTitle="Automatic tags"
        />
      )}
      <DeleteTagRule
        rule={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
