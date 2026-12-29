import { useMemo, useState } from "react"
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useUrlTab } from "@/lib/use-url-tab"
import { useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { BookOpenText, ListFilter, RefreshCw } from "lucide-react"

import {
  api,
  type ComplianceRule,
  type ComplianceRuleViolations,
  type ComplianceViolation,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DataTable, SortHeader } from "@/components/data-table"
import {
  affectedColumnsFor,
  AFFECTED_FLEX_COLUMN,
} from "@/components/columns/affected-columns"
import { KvCard, dash, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Markdown } from "@/components/markdown"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { TagBadge } from "@/components/cells/tag-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { useEolSettings } from "@/components/cells/eol-cell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { asksHosts } from "@/lib/filter-expr"
import { useMe } from "@/lib/use-me"
import {
  ObjectLink,
  RuleResult,
  isFailing,
} from "@/components/columns/compliance-columns"
import { RuleDialog } from "@/components/rules/rule-dialog"
import { ConnectionResults } from "@/components/compliance/connection-results"
import {
  CONNECTION_CHECKS,
  OBJECT_TYPE_LABEL,
  SeverityBadge,
  ruleSummary,
} from "@/components/compliance/compliance-shared"
import { ExpressionView } from "@/components/compliance/expression-view"
import { useComplianceFields } from "@/components/compliance/rule-form"
import { SegmentedTabs } from "@/components/segmented-tabs"

export const Route = createFileRoute("/compliance-rules/$id")({
  component: RuleDetailPage,
})

// The list endpoint whose rows each object type's affected table shows.
const AFFECTED_LIST_API: Record<string, string> = {
  prefix: "/api/prefixes/",
  ipaddress: "/api/ips/",
  device: "/api/devices/",
  vlan: "/api/vlans/",
  vrf: "/api/vrfs/",
  site: "/api/sites/",
  virtualmachine: "/api/virtual-machines/",
}

function RuleDetailPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["compliance-rule", id],
    queryFn: () => api<ComplianceRule>(`/api/compliance-rules/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body rule={q.data} />
}

function Body({ rule: r }: { rule: ComplianceRule }) {
  const nav = useNavigate()
  const { canDo } = useMe()
  const canEdit = canDo("compliancerule", "change")
  const canDelete = canDo("compliancerule", "delete")
  const [deleting, setDeleting] = useState(false)
  const [rawTab, setTab] = useUrlTab<
    "overview" | "results" | "affected" | "journal" | "history"
  >("overview")
  // `affected` was the Results tab's old name; old links still land on it.
  const tab = rawTab === "affected" ? "results" : rawTab
  // Fetched up front so the Results tab wears its count; the panel
  // reads the same query rather than running the engine a second time.
  const violations = useRuleViolations(r.id)
  // A connection check is read from its last background run.
  const connected = CONNECTION_CHECKS.has(r.check_type)
  const hosts =
    r.check_type === "expression" &&
    (asksHosts(r.condition) || asksHosts(r.scope))
  const config = r.check_type === "config"
  const judgedAt = connected
    ? violations.data?.result?.checked_at
    : violations.data?.evaluated_at

  return (
    <DetailShell
      backTo="/rules"
      backLabel="Rules"
      title={r.name}
      presence={{ type: "compliancerule", id: r.id }}
      edit={
        canEdit && (
          <EditButton to="/compliance-rules/$id/edit" params={{ id: r.id }} />
        )
      }
      remove={canDelete && <DeleteButton onClick={() => setDeleting(true)} />}
      hero={
        <DetailHero
          title={r.name}
          badges={
            <>
              {violations.data ? (
                <RuleResult
                  rule={violations.data.result ?? undefined}
                  enabled={r.enabled}
                />
              ) : (
                !r.enabled && <Badge variant="outline">Disabled</Badge>
              )}
              <SeverityBadge
                severity={r.severity}
                quiet={!isFailing(violations.data?.result ?? undefined)}
              />
            </>
          }
          subtitle={
            <span className="text-xs text-muted-foreground">
              {r.object_type_label} · {ruleSummary(r)}
              {judgedAt && !config && (
                <>
                  {" "}
                  · {connected ? "checked" : "evaluated"}{" "}
                  <TimeCell iso={judgedAt} />
                </>
              )}
            </span>
          }
          description={r.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        {
          value: "results",
          label: "Results",
          count: violations.data?.total,
        },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <RuleOverview
          rule={r}
          error={violations.data?.result?.error}
          notChecked={violations.data?.result?.not_checked}
        />
      </DetailTab>
      <DetailTab value="results">
        {r.remediation && (
          <div className="mb-4 rounded-lg border border-border bg-card px-4 py-3">
            <h2 className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-foreground uppercase">
              <BookOpenText className="h-3.5 w-3.5 text-muted-foreground" />
              How to fix
            </h2>
            <Markdown source={r.remediation} />
          </div>
        )}
        {connected || hosts || config ? (
          <ConnectionResults
            rule={r}
            hosts={hosts}
            config={config}
            notChecked={violations.data?.result?.not_checked}
          />
        ) : (
          <AffectedObjects
            violations={violations}
            ruleId={r.id}
            ruleName={r.name}
            objectTypes={
              r.object_types.length ? r.object_types : [r.object_type]
            }
            enabled={r.enabled}
          />
        )}
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="compliance.compliancerule" objectId={r.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel
          objectType="compliance.compliancerule"
          objectId={r.id}
        />
      </DetailTab>

      <RuleDialog
        what="delete"
        target={deleting ? { name: r.name, check: r } : null}
        onOpenChange={setDeleting}
        onDone={() => nav({ to: "/rules" })}
      />
    </DetailShell>
  )
}

/** Rule attributes that used to crowd the header, grouped into tables. Only the
 * name, severity and enabled state stay up top. */
function RuleOverview({
  rule: r,
  error,
  notChecked,
}: {
  rule: ComplianceRule
  error?: string | null
  notChecked?: string | null
}) {
  const types = r.object_types.length ? r.object_types : [r.object_type]
  const fields = useComplianceFields(types).data?.fields ?? []
  const rule: KvRow[] = [
    { label: "Enabled", value: r.enabled ? "Yes" : "No" },
    { label: "Blocks merging", value: r.blocks ? "Yes" : "No" },
    ...(r.made_from
      ? [
          {
            label: "Made from tag rule",
            value: (
              <Link
                to="/tag-rules/$id"
                params={{ id: r.made_from.id }}
                className="link"
              >
                {r.made_from.name}
              </Link>
            ),
          },
        ]
      : []),
    ...(
      [
        ["Tag while failing", r.fail_tags, r.fail_tagged],
        ["Tag while passing", r.pass_tags, r.pass_tagged],
      ] as const
    ).flatMap(([label, tags, on]) =>
      tags?.length
        ? [
            {
              label,
              value: (
                <span className="inline-flex flex-wrap items-center gap-1">
                  {tags.map((t) => (
                    <TagBadge key={t.id} tag={t} byRule />
                  ))}
                  <span className="num ml-1 text-muted-foreground">
                    on {(on ?? 0).toLocaleString()}{" "}
                    {on === 1 ? "host" : "hosts"}
                  </span>
                </span>
              ),
            },
          ]
        : []
    ),
    {
      label: "Severity",
      value: <SeverityBadge severity={r.severity} />,
    },
    ...(error
      ? [
          {
            label: "Broken",
            value: <span className="text-destructive">{error}</span>,
          },
        ]
      : []),
    ...(notChecked ? [{ label: "Not checked", value: notChecked }] : []),
  ]

  const appliesTo: KvRow[] = [
    {
      label: "Object types",
      value: types.map((t) => OBJECT_TYPE_LABEL[t] ?? t).join(", "),
    },
    {
      label: "Scope",
      value: (
        <ExpressionView
          expr={r.scope}
          refs={r.refs}
          fields={fields}
          empty="Every object"
        />
      ),
    },
  ]

  const check: KvRow[] = CONNECTION_CHECKS.has(r.check_type)
    ? [
        { label: "Check type", value: r.check_type_display || r.check_type },
        { label: "Must have", value: ruleSummary({ ...r, scope: null }) },
      ]
    : r.check_type === "config"
      ? [
          { label: "Check type", value: r.check_type_display || r.check_type },
          ...(r.config_block
            ? [
                {
                  label: "Blocks that start with",
                  value: mono(r.config_block),
                },
                {
                  label: "Only blocks that have",
                  value: mono(r.config_block_if ?? ""),
                },
              ]
            : []),
          { label: "Must have", value: pasted(r.config_has) },
          { label: "Must not have", value: pasted(r.config_has_not) },
          ...(r.config_regex
            ? [{ label: "Lines are patterns", value: "Yes" }]
            : []),
        ]
      : r.check_type === "expression"
        ? [
            {
              label: "Check type",
              value: r.check_type_display || r.check_type,
            },
            {
              label: "Must match",
              value: (
                <ExpressionView
                  expr={r.condition}
                  refs={r.refs}
                  fields={fields}
                />
              ),
            },
          ]
        : [
            {
              label: "Check type",
              value: r.check_type_display || r.check_type,
            },
            {
              label: "Condition",
              value: mono(ruleSummary({ ...r, scope: null })),
            },
            { label: "Field", value: mono(r.field) },
            { label: "Pattern", value: mono(r.pattern) },
            { label: "Tag", value: r.tag || dash },
            { label: "Custom field", value: mono(r.cf_key) },
          ]

  const record: KvRow[] = [
    ...(r.pack
      ? [
          { label: "Rule pack", value: r.pack.name },
          ...(r.pack.edited.length
            ? [{ label: "Edited since", value: r.pack.edited.join(", ") }]
            : []),
        ]
      : []),
    { label: "Created", value: <TimeCell iso={r.created_at} /> },
    { label: "Updated", value: <TimeCell iso={r.updated_at} /> },
  ]

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Rule" rows={rule} />
      <KvCard title="Applies to" rows={appliesTo} />
      <KvCard title="Check" rows={check} />
      <KvCard title="Record" rows={record} />
    </div>
  )
}

/** Lines as they were pasted. */
const pasted = (text: string | undefined) =>
  text?.trim() ? (
    <pre className="max-h-80 overflow-auto font-mono text-xs leading-5">
      {text.replace(/\s+$/, "")}
    </pre>
  ) : (
    dash
  )

/** Live evaluation of the rule against its tenant - {violations, objects,
 * total}. Owned by the detail page so the tab and the panel share one run. */
function useRuleViolations(ruleId: string) {
  return useQuery({
    queryKey: ["compliance-rule-violations", ruleId],
    queryFn: () =>
      api<ComplianceRuleViolations>(
        `/api/compliance-rules/${ruleId}/violations/`
      ),
    refetchOnWindowFocus: false,
  })
}

function AffectedObjects({
  violations: q,
  ruleId,
  ruleName,
  objectTypes,
  enabled,
}: {
  violations: ReturnType<typeof useRuleViolations>
  ruleId: string
  ruleName: string
  objectTypes: string[]
  enabled: boolean
}) {
  // One table per object type, picked by segmented tabs on a rule of
  // several; each wears its own type's columns.
  const [picked, setPicked] = useState(objectTypes[0])
  const objectType = objectTypes.includes(picked) ? picked : objectTypes[0]
  const byType = q.data?.result?.by_type
  // The genuine per-type table (prefix/IP/device/…) when we have a factory for
  // this object type; otherwise a generic object + type fallback.
  const { enabled: eolOn } = useEolSettings()
  const realColumns = useMemo(
    () => affectedColumnsFor(objectType, eolOn),
    [objectType, eolOn]
  )

  const fallbackColumns = useMemo<ColumnDef<ComplianceViolation>[]>(
    () => [
      {
        id: "object",
        accessorKey: "object_repr",
        header: ({ column }) => <SortHeader column={column} label="Object" />,
        cell: ({ row }) => (
          <ObjectLink
            objectType={row.original.object_type}
            id={row.original.object_id}
            label={row.original.object_repr}
          />
        ),
      },
      {
        id: "type",
        accessorKey: "object_type_label",
        header: "Type",
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground">
            {row.original.object_type_label}
          </span>
        ),
      },
    ],
    []
  )

  const total = q.data?.total ?? 0
  const notChecked = q.data?.result?.not_checked

  return (
    <div>
      <div className="mb-3 flex items-center gap-2">
        <h2 className="text-[11px] font-semibold tracking-wide text-foreground uppercase">
          Violating objects
        </h2>
        {q.data && !notChecked && (
          <Badge variant={total > 0 ? "destructive" : "success"}>{total}</Badge>
        )}
        <div className="ml-auto flex items-center gap-2">
          {total > 0 && (
            <Button size="sm" variant="outline" asChild>
              <Link
                to="/compliance"
                search={{ tab: "violations", rule: ruleId }}
              >
                <ListFilter className="h-3.5 w-3.5" />
                Triage
              </Link>
            </Button>
          )}
          <Button
            size="sm"
            variant="outline"
            onClick={() => q.refetch()}
            disabled={q.isFetching}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            {q.isFetching ? "Evaluating…" : "Re-evaluate"}
          </Button>
        </div>
      </div>

      {q.isError && <QueryError error={q.error} />}
      {q.isLoading && <Loading />}
      {q.data && total === 0 && (
        <EmptyState
          title={
            !enabled
              ? "This rule is disabled."
              : notChecked
                ? `Not checked: ${notChecked}`
                : "Nothing fails this rule."
          }
        />
      )}
      {q.data && total > 0 && objectTypes.length > 1 && (
        <SegmentedTabs
          className="mb-3"
          items={objectTypes.map((t) => ({
            value: t,
            label: OBJECT_TYPE_LABEL[t] ?? t,
            count: byType?.[t] ?? null,
          }))}
          value={objectType}
          onValueChange={setPicked}
        />
      )}
      {q.data && total > 0 && realColumns ? (
        <DataTable
          key={objectType}
          data={q.data.objects_by_type?.[objectType] ?? q.data.objects}
          columns={realColumns}
          flexColumn={AFFECTED_FLEX_COLUMN}
          tableId={`compliance-affected-${objectType}`}
          // The rows are the type's own list rows (served from its list
          // queryset, cut to what you may view), so its catalog applies.
          autoColumns={{ api: AFFECTED_LIST_API[objectType] ?? null }}
          exportName={`affected-${objectType}`}
          exportTitle={ruleName}
          searchable
          searchPlaceholder="Search objects…"
        />
      ) : q.data && total > 0 ? (
        <DataTable
          data={q.data.violations.filter((v) => v.object_type === objectType)}
          columns={fallbackColumns}
          flexColumn="object"
          exportTitle={ruleName}
          searchable
          searchPlaceholder="Search objects…"
        />
      ) : null}
    </div>
  )
}
