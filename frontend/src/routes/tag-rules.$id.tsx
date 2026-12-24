import { useState } from "react"
import { Link, createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { TagRule } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { TimeCell } from "@/components/cells/time-ago"
import {
  OBJECT_TYPE_LABEL,
  SeverityBadge,
} from "@/components/compliance/compliance-shared"
import { ExpressionView } from "@/components/compliance/expression-view"
import { useComplianceFields } from "@/components/compliance/rule-form"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { KvCard } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { RuleDialog } from "@/components/rules/rule-dialog"
import { TagRuleHostList } from "@/components/tag-rules/tag-rule-hosts"
import { TagRuleState, TagRuleSteps } from "@/components/columns/rule-columns"

export const Route = createFileRoute("/tag-rules/$id")({
  component: TagRulePage,
})

function TagRulePage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["tag-rule", id],
    queryFn: () => api<TagRule>(`/api/tag-rules/${id}/`),
    // A rule that was just saved is checked in the background.
    refetchInterval: (query) => {
      const r = query.state.data
      return r?.enabled &&
        !r.error &&
        (!r.checked_at || r.checked_at < r.updated_at)
        ? 2000
        : false
    },
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  return <TagRuleBody key={q.data.checked_at} rule={q.data} />
}

function TagRuleBody({ rule: r }: { rule: TagRule }) {
  const nav = useNavigate()
  const { canDo } = useMe()
  const canEdit = canDo("tag", "change")
  const [deleting, setDeleting] = useState(false)
  const [tab, setTab] = useUrlTab<"overview" | "hosts" | "history">("overview")
  return (
    <DetailShell
      backTo="/rules"
      backLabel="Rules"
      title={r.name}
      edit={
        canEdit && <EditButton to="/tag-rules/$id/edit" params={{ id: r.id }} />
      }
      remove={canEdit && <DeleteButton onClick={() => setDeleting(true)} />}
      hero={
        <DetailHero
          title={r.name}
          badges={<TagRuleState rule={r} />}
          subtitle={<TagRuleSteps rule={r} />}
          description={r.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "hosts", label: "Hosts", count: r.hosts },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <Overview rule={r} />
      </DetailTab>
      <DetailTab value="hosts">
        <TagRuleHostList rule={r} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="compliance.tagrule" objectId={r.id} />
      </DetailTab>
      <RuleDialog
        what="delete"
        target={
          deleting
            ? { name: r.name, tag: r, check: r.not_allowed ?? undefined }
            : null
        }
        onOpenChange={setDeleting}
        onDone={() => nav({ to: "/rules" })}
      />
    </DetailShell>
  )
}

function Overview({ rule: r }: { rule: TagRule }) {
  const fields = useComplianceFields(r.object_types).data?.fields ?? []
  const rows: KvRow[] = [
    ...(r.error
      ? [
          {
            label: "Stopped",
            value: <span className="text-destructive">{r.error}</span>,
          },
        ]
      : []),
    { label: "On", value: r.enabled ? "Yes" : "No" },
    {
      label: "Object types",
      value: r.object_types.map((t) => OBJECT_TYPE_LABEL[t] ?? t).join(", "),
    },
    {
      label: "Where",
      value: (
        <ExpressionView expr={r.condition} refs={r.refs} fields={fields} />
      ),
    },
    { label: "Tags", value: <TagRuleSteps rule={r} /> },
  ]
  const more: KvRow[] = [
    {
      label: "Also not allowed",
      value: r.not_allowed ? (
        <span className="inline-flex items-center gap-2">
          <SeverityBadge severity={r.not_allowed.severity} />
          <Link
            to="/compliance-rules/$id"
            params={{ id: r.not_allowed.id }}
            className="link"
          >
            {r.not_allowed.name}
          </Link>
        </span>
      ) : (
        "No"
      ),
    },
    { label: "When it no longer matches", value: r.keep ? "Keep" : "Remove" },
    {
      label: "Tags set by hand",
      value: r.take_over ? "Removed where it doesn't match" : "Left alone",
    },
    {
      label: "Runs with the rights of",
      value: r.runs_as_name || "Nobody",
    },
    {
      label: "Last checked",
      value: r.checked_at ? <TimeCell iso={r.checked_at} /> : "-",
    },
  ]
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Rule" rows={rows} />
      <KvCard title="Tags" rows={more} />
    </div>
  )
}
