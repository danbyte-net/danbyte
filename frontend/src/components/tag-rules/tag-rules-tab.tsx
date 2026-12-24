import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { UseQueryResult } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"

import type { ComplianceRule, Paginated, Tag, TagRule } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { versionText } from "@/lib/filter-expr"
import { useMe } from "@/lib/use-me"
import { TagBadge } from "@/components/cells/tag-badge"
import { TimeCell } from "@/components/cells/time-ago"
import {
  CONNECTION_CHECKS,
  OBJECT_TYPE_LABEL,
  exprSummary,
  ruleSummary,
} from "@/components/compliance/compliance-shared"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { RowActions } from "@/components/row-actions"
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

/** What the list shows: a tag rule, or a governance rule that sets tags. */
type Row =
  { kind: "tag"; rule: TagRule } | { kind: "governance"; rule: ComplianceRule }

/** The governance rules that set tags. */
export function useGovernanceRules() {
  const { canDo } = useMe()
  return useQuery({
    queryKey: ["compliance-rules"],
    queryFn: () => apiAll<ComplianceRule>("/api/compliance-rules/"),
    enabled: canDo("compliancerule", "view"),
    select: (d) =>
      d.results.filter((r) => r.fail_tags?.length || r.pass_tags?.length),
  })
}

const tagsOf = (r: Row): Tag[] =>
  r.kind === "tag"
    ? r.rule.steps.flatMap((s) => s.tags)
    : [...(r.rule.fail_tags ?? []), ...(r.rule.pass_tags ?? [])]

function GovernanceTags({ rule }: { rule: ComplianceRule }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {(
        [
          ["fails", rule.fail_tags],
          ["passes", rule.pass_tags],
        ] as const
      ).map(
        ([when, tags]) =>
          !!tags?.length && (
            <span key={when} className="inline-flex items-center gap-1">
              <span className="text-[12px] whitespace-nowrap text-muted-foreground">
                {when}
              </span>
              {tags.map((t) => (
                <TagBadge key={t.id} tag={t} byRule />
              ))}
            </span>
          )
      )}
    </div>
  )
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
  const canGovern = canDo("compliancerule", "change")
  const [deleting, setDeleting] = useState<TagRule | null>(null)
  const [find, setFind] = useState("")
  const governance = useGovernanceRules()
  const all = useMemo<Row[]>(
    () => [
      ...(query.data?.results ?? []).map((rule) => ({
        kind: "tag" as const,
        rule,
      })),
      ...(governance.data ?? []).map((rule) => ({
        kind: "governance" as const,
        rule,
      })),
    ],
    [query.data, governance.data]
  )
  const rows = useMemo(() => {
    const q = find.trim().toLowerCase()
    return all.filter(
      (r) =>
        !q ||
        r.rule.name.toLowerCase().includes(q) ||
        tagsOf(r).some((t) => t.name.toLowerCase().includes(q))
    )
  }, [all, find])
  const columns = useMemo<ColumnDef<Row>[]>(
    () => [
      {
        id: "name",
        accessorFn: (r) => r.rule.name,
        header: ({ column }) => <SortHeader column={column} label="Rule" />,
        cell: ({ row: { original: r } }) => (
          <Link
            to={r.kind === "tag" ? "/tag-rules/$id" : "/compliance-rules/$id"}
            params={{ id: r.rule.id }}
            className="link"
          >
            {r.rule.name}
          </Link>
        ),
      },
      {
        id: "kind",
        accessorFn: (r) => (r.kind === "tag" ? "Tag rule" : "Governance rule"),
        header: ({ column }) => <SortHeader column={column} label="Kind" />,
        cell: ({ getValue }) => (
          <span className="whitespace-nowrap text-muted-foreground">
            {getValue<string>()}
          </span>
        ),
      },
      {
        id: "state",
        accessorFn: (r) =>
          !r.rule.enabled ? 2 : r.kind === "tag" && r.rule.error ? 0 : 1,
        header: ({ column }) => <SortHeader column={column} label="State" />,
        cell: ({ row: { original: r } }) =>
          r.kind === "tag" ? (
            <TagRuleState rule={r.rule} />
          ) : r.rule.enabled ? (
            <Badge variant="success">On</Badge>
          ) : (
            <Badge variant="outline">Off</Badge>
          ),
      },
      {
        id: "tags",
        accessorFn: (r) =>
          tagsOf(r)
            .map((t) => t.name)
            .join(", "),
        header: "Tags",
        cell: ({ row: { original: r } }) =>
          r.kind === "tag" ? (
            <TagRuleSteps rule={r.rule} />
          ) : (
            <GovernanceTags rule={r.rule} />
          ),
      },
      {
        id: "hosts",
        accessorFn: (r) =>
          r.kind === "tag" ? r.rule.hosts : (r.rule.tagged_hosts ?? 0),
        header: ({ column }) => <SortHeader column={column} label="Hosts" />,
        cell: ({ row: { original: r }, getValue }) => (
          <Link
            to={r.kind === "tag" ? "/tag-rules/$id" : "/compliance-rules/$id"}
            params={{ id: r.rule.id }}
            search={{ tab: r.kind === "tag" ? "hosts" : "results" } as never}
            className="link num"
          >
            {getValue<number>().toLocaleString()}
          </Link>
        ),
      },
      {
        id: "condition",
        accessorFn: (r) =>
          r.kind === "tag"
            ? exprSummary(r.rule.condition, r.rule.refs)
            : ruleSummary(r.rule),
        header: "Where",
        cell: ({ getValue }) => (
          <span className="text-[12px] text-muted-foreground">
            {getValue<string>()}
          </span>
        ),
      },
      {
        id: "applies",
        accessorFn: (r) =>
          r.rule.object_types.map((t) => OBJECT_TYPE_LABEL[t] ?? t).join(", "),
        header: "Applies to",
        cell: ({ getValue }) => (
          <span className="text-muted-foreground">{getValue<string>()}</span>
        ),
      },
      {
        id: "checked",
        // A governance rule only keeps a time where a background run judges it.
        accessorFn: (r) =>
          r.kind === "tag" || CONNECTION_CHECKS.has(r.rule.check_type)
            ? r.rule.checked_at
            : null,
        header: ({ column }) => <SortHeader column={column} label="Checked" />,
        cell: ({ getValue }) => {
          const at = getValue<string | null>()
          return at ? (
            <TimeCell iso={at} />
          ) : (
            <span className="text-muted-foreground">-</span>
          )
        },
      },
      {
        id: "actions",
        enableHiding: false,
        cell: ({ row: { original: r } }) => (
          <RowActions
            editTo={
              r.kind === "tag"
                ? canEdit
                  ? "/tag-rules/$id/edit"
                  : undefined
                : canGovern
                  ? "/compliance-rules/$id/edit"
                  : undefined
            }
            editParams={{ id: r.rule.id }}
            onDelete={
              r.kind === "tag" && canEdit
                ? () => setDeleting(r.rule)
                : undefined
            }
          />
        ),
      },
    ],
    [canEdit, canGovern]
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
      {query.data && all.length === 0 ? (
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
