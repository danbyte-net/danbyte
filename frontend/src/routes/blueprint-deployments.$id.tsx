import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { Trash2 } from "lucide-react"

import { api } from "@/lib/api"
import type { BlueprintDeployment, BlueprintDeploymentObject } from "@/lib/api"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { useUrlTab } from "@/lib/use-url-tab"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmptyState } from "@/components/empty-state"
import { KvCard, dash } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { OverviewTable } from "@/components/overview-table"
import { QueryError } from "@/components/query-error"
import { TimeCell } from "@/components/cells/time-ago"
import { CodeEditor } from "@/components/code-editor"
import { Badge } from "@/components/ui/badge"
import { DeployRoleBadge } from "@/components/blueprints/deploy-role"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { Button } from "@/components/ui/button"
import { KIND_ONE } from "@/components/blueprints/kinds"
import { DeploymentComparePanel } from "@/components/blueprints/compare-panel"
import { DeploymentStateBadge } from "@/components/blueprints/deployment-state"
import { PartsCard } from "@/components/blueprints/parts-card"
import { RemoveDeploymentDialog } from "@/components/blueprints/remove-deployment-dialog"

export const Route = createFileRoute("/blueprint-deployments/$id")({
  component: DeploymentPage,
})

function DeploymentPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["blueprint-deployment", id],
    queryFn: () =>
      api<BlueprintDeployment>(`/api/blueprint-deployments/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body d={q.data} />
}

/** One made object: a link to it, or why there is none. */
function ObjectName({ o }: { o: BlueprintDeploymentObject }) {
  if (o.hidden)
    return <span className="text-muted-foreground">Not visible to you</span>
  const route = OBJECT_DETAIL_ROUTES[o.object_type]
  if (!o.exists)
    return (
      <span className="flex items-center gap-2">
        <span className="text-muted-foreground line-through">{o.name}</span>
        <Badge variant="secondary">Deleted</Badge>
      </span>
    )
  if (!route || !o.id) return <span>{o.name}</span>
  return (
    <Link to={route} params={{ id: o.id }} className="link whitespace-nowrap">
      {o.name}
    </Link>
  )
}

const OBJECT_COLUMNS: SimpleColumn<BlueprintDeploymentObject>[] = [
  {
    id: "kind",
    header: "Kind",
    cell: (o) => (
      <span className="whitespace-nowrap text-muted-foreground">
        {KIND_ONE[o.kind] ?? o.kind}
      </span>
    ),
  },
  { id: "name", header: "Object", cell: (o) => <ObjectName o={o} /> },
  {
    id: "role",
    header: "Role",
    cell: (o) => <DeployRoleBadge role={o.role} />,
  },
  {
    id: "ref",
    header: "Ref",
    cell: (o) =>
      o.ref ? <span className="font-mono text-[12px]">{o.ref}</span> : dash,
  },
]

function Body({ d }: { d: BlueprintDeployment }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "compare" | "yaml" | "journal" | "history"
  >("overview")
  const [removing, setRemoving] = useState(false)
  const objects = d.objects ?? []
  const values = Object.entries(d.values)
  const pc = d.planned_change
  return (
    <DetailShell
      backTo="/blueprint-deployments"
      backLabel="Blueprint deployments"
      title={`${d.blueprint_name} at ${d.site.name}`}
      remove={
        d.can_remove && (
          <Button
            variant="outline"
            size="sm"
            className="text-destructive"
            onClick={() => setRemoving(true)}
          >
            <Trash2 className="h-3.5 w-3.5" /> Remove deployment
          </Button>
        )
      }
      hero={
        <DetailHero
          title={`${d.blueprint_name} at ${d.site.name}`}
          badges={<DeploymentStateBadge state={d.state} />}
          subtitle={d.summary_text}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(d.state === "applied"
          ? [{ value: "compare", label: "Compare" }]
          : []),
        { value: "yaml", label: "YAML" },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <RemoveDeploymentDialog
        deployment={d}
        open={removing}
        onOpenChange={setRemoving}
      />
      <DetailTab value="overview">
        <div className="grid gap-4">
          <KvCard
            title="Deployment"
            rows={[
              {
                label: "Blueprint",
                value: d.blueprint ? (
                  <Link
                    to="/blueprints/$id"
                    params={{ id: d.blueprint.id }}
                    className="link"
                  >
                    {d.blueprint_name} v{d.blueprint_version}
                  </Link>
                ) : (
                  `${d.blueprint_name} v${d.blueprint_version}`
                ),
              },
              {
                label: "Version",
                value:
                  d.version && d.blueprint ? (
                    <Link
                      to="/blueprints/$id"
                      params={{ id: d.blueprint.id }}
                      search={{ tab: "versions" }}
                      className="link"
                    >
                      v{d.version.version}
                    </Link>
                  ) : (
                    <span className="text-muted-foreground">
                      Not a saved version
                    </span>
                  ),
              },
              {
                label: "Site",
                value: (
                  <Link
                    to="/sites/$id"
                    params={{ id: d.site.id }}
                    className="link"
                  >
                    {d.site.name}
                  </Link>
                ),
              },
              { label: "Location", value: d.location?.name ?? dash },
              { label: "By", value: d.created_by?.name ?? dash },
              d.state === "planned"
                ? { label: "Planned", value: <TimeCell iso={d.created_at} /> }
                : {
                    label: "Deployed",
                    value: <TimeCell iso={d.applied_at ?? d.created_at} />,
                  },
              ...(pc
                ? [
                    {
                      label: "Planned change",
                      value:
                        pc.task && pc.board ? (
                          <Link
                            to="/planning/$boardId/tasks/$taskId"
                            params={{ boardId: pc.board, taskId: pc.task }}
                            className="link"
                          >
                            {pc.title}
                          </Link>
                        ) : (
                          <Link to="/planning" className="link">
                            {pc.title}
                          </Link>
                        ),
                    },
                  ]
                : []),
              ...(d.state === "removed"
                ? [
                    {
                      label: "Removed",
                      value: (
                        <span className="flex items-center gap-1.5 whitespace-nowrap">
                          <TimeCell iso={d.removed_at ?? d.created_at} />
                          {d.removed_by && (
                            <span className="text-muted-foreground">
                              by {d.removed_by.name}
                            </span>
                          )}
                        </span>
                      ),
                    },
                  ]
                : []),
              { label: "Change log", value: d.cause || dash },
            ]}
          />
          {values.length > 0 && (
            <KvCard
              title="Settings"
              rows={values.map(([k, v]) => ({
                label: k,
                value: (
                  <span className="font-mono text-[12px]">
                    {typeof v === "object" ? JSON.stringify(v) : String(v)}
                  </span>
                ),
              }))}
            />
          )}
          <PartsCard
            parts={d.parts}
            filename={`deployment-${d.numid ?? d.id}-parts`}
          />
          {objects.length === 0 ? (
            <EmptyState
              title={
                d.state === "planned"
                  ? "Nothing is made until its planned change is applied."
                  : "Made nothing."
              }
            />
          ) : (
            <OverviewTable
              title="Objects"
              count={objects.length}
              columns={OBJECT_COLUMNS}
              data={objects}
              getRowKey={(o, i) => `${o.object_type}${o.id ?? i}`}
            />
          )}
        </div>
      </DetailTab>
      {d.state === "applied" && (
        <DetailTab value="compare">
          <DeploymentComparePanel id={d.id} />
        </DetailTab>
      )}
      <DetailTab value="yaml">
        <CodeEditor
          value={d.body}
          language="yaml"
          readOnly
          height="32rem"
          aria-label="Blueprint YAML as deployed"
        />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel
          objectType="blueprints.blueprintdeployment"
          objectId={d.id}
        />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel
          objectType="blueprints.blueprintdeployment"
          objectId={d.id}
        />
      </DetailTab>
    </DetailShell>
  )
}
